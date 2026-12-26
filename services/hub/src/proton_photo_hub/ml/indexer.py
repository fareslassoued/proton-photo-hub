"""Resumable asynchronous batch indexer combining semantic embeddings and face analysis."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import FaceDetectionRecord
from proton_photo_hub.db.repositories import MediaRepository, PeopleRepository, VectorRepository
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.crops import generate_face_crop
from proton_photo_hub.ml.embeddings import SemanticEmbedder, l2_normalize
from proton_photo_hub.ml.faces import FaceAnalyzer
from proton_photo_hub.ml.ocr import OcrEngine, StubOcrEngine


@dataclass(frozen=True)
class IndexBatchResult:
    indexed: int
    skipped: int
    failed: int
    clustered: int


@dataclass(frozen=True)
class OcrBatchResult:
    processed: int
    with_text: int
    embedded: int
    failed: int


def _bbox_iou(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    union = max(0.0, aw * ah) + max(0.0, bw * bh) - inter
    return inter / union if union > 0.0 else 0.0


def _match_preserved_detection(
    face_bbox: tuple[float, float, float, float],
    face_embedding: np.ndarray,
    preserved: list[FaceDetectionRecord],
    used_ids: set[int],
) -> FaceDetectionRecord | None:
    best_det: FaceDetectionRecord | None = None
    best_score = -1.0
    norm_face = l2_normalize(face_embedding)
    for det in preserved:
        if det.id in used_ids:
            continue
        iou = _bbox_iou(face_bbox, det.bbox)
        cos = float(np.dot(norm_face, l2_normalize(det.embedding)))
        if iou >= 0.4 or cos >= 0.75:
            score = max(iou, cos)
            if score > best_score:
                best_score = score
                best_det = det
    return best_det


class VisualIndexer:
    """Indexes pending Media Items locally in resumable batches."""

    def __init__(
        self,
        *,
        db: Database,
        embedder: SemanticEmbedder,
        face_analyzer: FaceAnalyzer,
        clustering: FaceClusteringService,
        face_crops_dir: Path,
        model_version: str,
        ocr_engine: OcrEngine | None = None,
        ocr_enabled: bool = True,
        ocr_min_embed_chars: int = 12,
        index_video_thumbnails: bool = True,
        detect_video_faces: bool = True,
        index_batch_size: int = 8,
    ) -> None:
        self._db = db
        self._embedder = embedder
        self._face_analyzer = face_analyzer
        self._clustering = clustering
        self._ocr_engine: OcrEngine = ocr_engine or StubOcrEngine()
        self.ocr_enabled = ocr_enabled
        self.ocr_min_embed_chars = ocr_min_embed_chars
        self.index_video_thumbnails = index_video_thumbnails
        self.detect_video_faces = detect_video_faces
        self.index_batch_size = max(1, index_batch_size)
        self.face_crops_dir = face_crops_dir
        self.model_version = model_version
        self._media_repo = MediaRepository(db)
        self._vec_repo = VectorRepository(db)
        self._people_repo = PeopleRepository(db)
        self._index_lock = threading.Lock()
        self.face_crops_dir.mkdir(parents=True, exist_ok=True)

    def index_pending_batch(self, *, limit: int = 100) -> IndexBatchResult:
        with self._index_lock:
            return self._index_pending_batch_unlocked(limit=limit)

    def _process_faces(
        self,
        item: object,
        thumb_path: Path,
        detected_faces: list[object],
        touched_people: set[int],
    ) -> None:
        # Preserve manual_lock and ignored detections across model-version re-indexing.
        preserved = [
            det
            for det in self._people_repo.list_detections_for_media(item.id)  # type: ignore[attr-defined]
            if det.manual_lock or det.ignored
        ]
        self._people_repo.delete_unlocked_detections_for_media(item.id)  # type: ignore[attr-defined]
        used_preserved_ids: set[int] = set()
        for face in detected_faces:
            matched = _match_preserved_detection(
                face.bbox,  # type: ignore[attr-defined]
                face.embedding,  # type: ignore[attr-defined]
                preserved,
                used_preserved_ids,
            )
            if matched is not None:
                used_preserved_ids.add(matched.id)
                crop_path = self.face_crops_dir / f"{matched.id}.webp"
                generate_face_crop(thumb_path, face.bbox, crop_path)  # type: ignore[attr-defined]
                self._people_repo.update_detection_features(
                    matched.id,
                    bbox=face.bbox,  # type: ignore[attr-defined]
                    confidence=face.confidence,  # type: ignore[attr-defined]
                    embedding=face.embedding,  # type: ignore[attr-defined]
                    crop_path=str(crop_path),
                )
                self._vec_repo.upsert_face_embedding(matched.id, face.embedding)  # type: ignore[attr-defined]
                if matched.person_id is not None:
                    touched_people.add(matched.person_id)
                continue

            det = self._people_repo.add_detection(
                media_id=item.id,  # type: ignore[attr-defined]
                bbox=face.bbox,  # type: ignore[attr-defined]
                confidence=face.confidence,  # type: ignore[attr-defined]
                embedding=face.embedding,  # type: ignore[attr-defined]
            )
            self._vec_repo.upsert_face_embedding(det.id, face.embedding)  # type: ignore[attr-defined]
            crop_path = self.face_crops_dir / f"{det.id}.webp"
            generate_face_crop(thumb_path, face.bbox, crop_path)  # type: ignore[attr-defined]
            self._people_repo.set_detection_crop_path(det.id, str(crop_path))
            self._clustering.assign_or_queue(det.id)

    def _embed_chunk(
        self, chunk: list[tuple[object, Path]]
    ) -> tuple[list[np.ndarray | None], list[str | None]]:
        vectors: list[np.ndarray | None] = [None] * len(chunk)
        errors: list[str | None] = [None] * len(chunk)
        if hasattr(self._embedder, "embed_images"):
            try:
                batch_vectors = self._embedder.embed_images([path for _, path in chunk])  # type: ignore[attr-defined]
                if len(batch_vectors) != len(chunk):
                    raise RuntimeError("Batch embedder returned wrong number of vectors")
                vectors = [np.asarray(vec, dtype=np.float32) for vec in batch_vectors]
                return vectors, errors
            except (OSError, ValueError, RuntimeError):
                pass
        for index, (_, thumb_path) in enumerate(chunk):
            try:
                vectors[index] = np.asarray(
                    self._embedder.embed_image(thumb_path), dtype=np.float32
                )
            except (OSError, ValueError, RuntimeError) as exc:
                errors[index] = str(exc)
        return vectors, errors

    def _index_pending_batch_unlocked(self, *, limit: int = 100) -> IndexBatchResult:
        pending = self._media_repo.list_pending_index(
            model_version=self.model_version,
            media_type=None,
            limit=limit,
            include_skipped_videos_with_thumbnails=self.index_video_thumbnails,
            include_video_face_backfill=self.detect_video_faces,
        )
        indexed = 0
        skipped = 0
        failed = 0
        touched_people: set[int] = set()

        def _is_video_face_only(item: object) -> bool:
            return (
                item.media_type == "video"  # type: ignore[attr-defined]
                and item.indexed_status == "indexed"  # type: ignore[attr-defined]
                and item.indexed_model_version == self.model_version  # type: ignore[attr-defined]
                and not item.video_faces_checked  # type: ignore[attr-defined]
                and bool(item.thumbnail_path)  # type: ignore[attr-defined]
            )

        video_face_only = [item for item in pending if _is_video_face_only(item)]
        to_embed = [item for item in pending if not _is_video_face_only(item)]

        for item in video_face_only:
            thumb_path = Path(item.thumbnail_path or "")
            if not item.thumbnail_path or not thumb_path.exists():
                self._media_repo.mark_failed(
                    item.id, error=f"Thumbnail not found: {thumb_path}"
                )
                failed += 1
                continue
            try:
                detected_faces = self._face_analyzer.detect_faces(thumb_path)
                self._process_faces(item, thumb_path, detected_faces, touched_people)
            except (OSError, ValueError, RuntimeError) as exc:
                self._media_repo.mark_failed(item.id, error=str(exc))
                failed += 1
                continue
            self._media_repo.mark_video_faces_checked(item.id, checked=True)

        candidates: list[tuple[object, Path]] = []
        for item in to_embed:
            if item.media_type == "video":
                if not self.index_video_thumbnails or not item.thumbnail_path:
                    self._media_repo.mark_skipped(item.id, model_version=self.model_version)
                    skipped += 1
                    continue
                thumb_path = Path(item.thumbnail_path)
                if not thumb_path.exists():
                    self._media_repo.mark_failed(
                        item.id, error=f"Thumbnail not found: {thumb_path}"
                    )
                    failed += 1
                    continue
                candidates.append((item, thumb_path))
                continue

            if not item.thumbnail_path:
                self._media_repo.mark_failed(item.id, error="Missing thumbnail path")
                failed += 1
                continue
            thumb_path = Path(item.thumbnail_path)
            if not thumb_path.exists():
                self._media_repo.mark_failed(item.id, error=f"Thumbnail not found: {thumb_path}")
                failed += 1
                continue
            candidates.append((item, thumb_path))

        for start in range(0, len(candidates), self.index_batch_size):
            chunk = candidates[start : start + self.index_batch_size]
            vectors, errors = self._embed_chunk(chunk)
            for (item, thumb_path), vector, embed_error in zip(
                chunk, vectors, errors, strict=True
            ):
                if vector is None:
                    self._media_repo.mark_failed(
                        item.id, error=embed_error or "Semantic embedding failed"
                    )
                    failed += 1
                    continue

                should_scan_faces = item.media_type == "photo" or (
                    item.media_type == "video" and self.detect_video_faces
                )
                detected_faces: list[object] = []
                face_error: str | None = None
                if should_scan_faces:
                    try:
                        detected_faces = list(self._face_analyzer.detect_faces(thumb_path))
                    except (OSError, ValueError, RuntimeError) as exc:
                        face_error = str(exc)
                if face_error is not None:
                    self._media_repo.mark_failed(item.id, error=face_error)
                    failed += 1
                    continue

                self._vec_repo.upsert_media_embedding(item.id, vector)
                if should_scan_faces:
                    try:
                        self._process_faces(item, thumb_path, detected_faces, touched_people)
                    except (OSError, ValueError, RuntimeError) as exc:
                        self._media_repo.mark_failed(item.id, error=str(exc))
                        failed += 1
                        continue
                self._media_repo.mark_indexed(item.id, model_version=self.model_version)
                if item.media_type == "video":
                    self._media_repo.mark_video_faces_checked(
                        item.id, checked=self.detect_video_faces
                    )
                indexed += 1

        for person_id in touched_people:
            self._clustering.recompute_person_centroid(person_id)

        clustered = self._clustering.cluster_unassigned()
        return IndexBatchResult(
            indexed=indexed,
            skipped=skipped,
            failed=failed,
            clustered=clustered,
        )

    def index_pending_ocr_batch(self, *, limit: int = 50) -> OcrBatchResult:
        if not self.ocr_enabled or limit <= 0:
            return OcrBatchResult(processed=0, with_text=0, embedded=0, failed=0)

        pending = self._media_repo.list_pending_ocr(limit=limit)
        processed = 0
        with_text = 0
        embedded = 0
        failed = 0
        embed_fn = getattr(self._embedder, "embed_document", self._embedder.embed_query)

        for item in pending:
            if not item.thumbnail_path:
                self._media_repo.set_ocr_result(item.id, ocr_text=None, status="failed")
                failed += 1
                continue
            thumb_path = Path(item.thumbnail_path)
            if not thumb_path.exists():
                self._media_repo.set_ocr_result(item.id, ocr_text=None, status="failed")
                failed += 1
                continue
            try:
                raw_text = self._ocr_engine.extract_text(thumb_path).strip()
                cleaned = raw_text if len(raw_text) >= 4 else None
                self._media_repo.set_ocr_result(item.id, ocr_text=cleaned, status="done")
                processed += 1
                if cleaned is not None:
                    with_text += 1
                    if len(cleaned) >= self.ocr_min_embed_chars:
                        doc_vec = embed_fn(cleaned[:4000])
                        self._vec_repo.upsert_ocr_embedding(item.id, doc_vec)
                        embedded += 1
            except (OSError, ValueError, RuntimeError):
                self._media_repo.set_ocr_result(item.id, ocr_text=None, status="failed")
                failed += 1

        return OcrBatchResult(
            processed=processed,
            with_text=with_text,
            embedded=embedded,
            failed=failed,
        )
