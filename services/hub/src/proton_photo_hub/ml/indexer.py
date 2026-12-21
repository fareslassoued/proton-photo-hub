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
    ) -> None:
        self._db = db
        self._embedder = embedder
        self._face_analyzer = face_analyzer
        self._clustering = clustering
        self._ocr_engine: OcrEngine = ocr_engine or StubOcrEngine()
        self.ocr_enabled = ocr_enabled
        self.ocr_min_embed_chars = ocr_min_embed_chars
        self.index_video_thumbnails = index_video_thumbnails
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

    def _index_pending_batch_unlocked(self, *, limit: int = 100) -> IndexBatchResult:
        pending = self._media_repo.list_pending_index(
            model_version=self.model_version,
            media_type=None,
            limit=limit,
            include_skipped_videos_with_thumbnails=self.index_video_thumbnails,
        )
        indexed = 0
        skipped = 0
        failed = 0
        touched_people: set[int] = set()

        for item in pending:
            if item.media_type == "video":
                if not self.index_video_thumbnails or not item.thumbnail_path:
                    self._media_repo.mark_skipped(item.id, model_version=self.model_version)
                    skipped += 1
                    continue
                video_thumb_path = Path(item.thumbnail_path)
                if not video_thumb_path.exists():
                    self._media_repo.mark_failed(
                        item.id, error=f"Thumbnail not found: {video_thumb_path}"
                    )
                    failed += 1
                    continue
                try:
                    semantic_vec = self._embedder.embed_image(video_thumb_path)
                except (OSError, ValueError, RuntimeError) as exc:
                    self._media_repo.mark_failed(item.id, error=str(exc))
                    failed += 1
                    continue
                self._vec_repo.upsert_media_embedding(item.id, semantic_vec)
                self._media_repo.mark_indexed(item.id, model_version=self.model_version)
                indexed += 1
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

            try:
                semantic_vec = self._embedder.embed_image(thumb_path)
                detected_faces = self._face_analyzer.detect_faces(thumb_path)
            except (OSError, ValueError, RuntimeError) as exc:
                self._media_repo.mark_failed(item.id, error=str(exc))
                failed += 1
                continue

            self._vec_repo.upsert_media_embedding(item.id, semantic_vec)

            # Preserve manual_lock and ignored detections across model-version re-indexing.
            preserved = [
                det
                for det in self._people_repo.list_detections_for_media(item.id)
                if det.manual_lock or det.ignored
            ]
            self._people_repo.delete_unlocked_detections_for_media(item.id)
            used_preserved_ids: set[int] = set()

            for face in detected_faces:
                matched = _match_preserved_detection(
                    face.bbox, face.embedding, preserved, used_preserved_ids
                )
                if matched is not None:
                    used_preserved_ids.add(matched.id)
                    crop_path = self.face_crops_dir / f"{matched.id}.webp"
                    generate_face_crop(thumb_path, face.bbox, crop_path)
                    self._people_repo.update_detection_features(
                        matched.id,
                        bbox=face.bbox,
                        confidence=face.confidence,
                        embedding=face.embedding,
                        crop_path=str(crop_path),
                    )
                    self._vec_repo.upsert_face_embedding(matched.id, face.embedding)
                    if matched.person_id is not None:
                        touched_people.add(matched.person_id)
                    continue

                det = self._people_repo.add_detection(
                    media_id=item.id,
                    bbox=face.bbox,
                    confidence=face.confidence,
                    embedding=face.embedding,
                )
                self._vec_repo.upsert_face_embedding(det.id, face.embedding)
                crop_path = self.face_crops_dir / f"{det.id}.webp"
                generate_face_crop(thumb_path, face.bbox, crop_path)
                self._people_repo.set_detection_crop_path(det.id, str(crop_path))
                self._clustering.assign_new_detection(det.id)

            self._media_repo.mark_indexed(item.id, model_version=self.model_version)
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
