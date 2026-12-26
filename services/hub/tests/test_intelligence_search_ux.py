from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import MediaRepository, PeopleRepository, VectorRepository
from proton_photo_hub.grouping.people import PeopleService
from proton_photo_hub.ml.clustering import FaceClusteringService, _compute_prototypes
from proton_photo_hub.ml.faces import DetectedFace
from proton_photo_hub.ml.indexer import VisualIndexer
from proton_photo_hub.search.engine import HybridSearchEngine, SearchFilters
from proton_photo_hub.search.parser import parse_query

MODEL_VERSION = "embeddinggemma2-440m+buffalo_l"


def _basis(dim: int, *weights: tuple[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for idx, val in weights:
        vec[idx] = val
    return vec / np.linalg.norm(vec)


def _save_webp(path: Path, color: tuple[int, int, int]) -> Path:
    Image.new("RGB", (64, 64), color=color).save(path, format="WEBP")
    return path


def _make_media(media_repo: MediaRepository, uid: str, **kwargs: object) -> int:
    defaults: dict[str, object] = {
        "uid": uid,
        "media_type": "photo",
        "filename": f"{uid}.jpg",
        "captured_at": "2024-06-01T00:00:00+00:00",
    }
    defaults.update(kwargs)
    return media_repo.upsert(**defaults).id  # type: ignore[arg-type]


class _FixedEmbedder:
    dim = 768

    def __init__(
        self,
        image_vectors: dict[str, np.ndarray] | None = None,
        query_vectors: dict[str, np.ndarray] | None = None,
    ) -> None:
        self._image_vectors = image_vectors or {}
        self._query_vectors = query_vectors or {}

    def embed_image(self, image_path: Path) -> np.ndarray:
        return self._image_vectors.get(str(image_path), _basis(768, (0, 1.0)))

    def embed_query(self, text: str) -> np.ndarray:
        return self._query_vectors.get(text.strip().lower(), _basis(768, (0, 1.0)))


class _SpyFaceAnalyzer:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def detect_faces(self, image_path: Path) -> list[DetectedFace]:
        self.calls.append(str(image_path))
        return []


class _SpyOcrEngine:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def extract_text(self, image_path: Path) -> str:
        self.calls.append(str(image_path))
        return ""


def test_compute_prototypes_diversity_outlier_guard_and_determinism() -> None:
    a1 = _basis(512, (0, 1.0))
    a2 = _basis(512, (0, 0.99), (10, 0.1))
    b1 = _basis(512, (1, 1.0))
    b2 = _basis(512, (1, 0.98), (11, 0.15))
    b3 = _basis(512, (1, 0.97), (12, 0.2))
    vectors = np.stack([a1, a2, b1, b2, b3], axis=0)

    first = _compute_prototypes(vectors, [False] * 5, max_prototypes=5)
    second = _compute_prototypes(vectors, [False] * 5, max_prototypes=5)
    assert [count for _, count in first] == [3, 2]
    assert len(second) == len(first)
    assert [count for _, count in second] == [3, 2]
    for (proto_a, _), (proto_b, _) in zip(first, second, strict=True):
        assert np.allclose(proto_a, proto_b)
        assert float(np.linalg.norm(proto_a)) == pytest.approx(1.0, abs=1e-5)

    # Diversity gate: tightly clustered vectors stop at a single prototype.
    similar = np.stack(
        [
            _basis(512, (5, 1.0)),
            _basis(512, (5, 0.995), (6, 0.05)),
            _basis(512, (5, 0.99), (7, 0.08)),
        ],
        axis=0,
    )
    gated = _compute_prototypes(similar, [False, False, False], max_prototypes=5)
    assert len(gated) == 1
    assert gated[0][1] == 3

    # Outlier guard: singleton unlocked cluster is dropped; locked singleton is retained.
    mixed = np.stack([a1, a2, _basis(512, (9, 1.0))], axis=0)
    guarded = _compute_prototypes(mixed, [False, False, False], max_prototypes=5)
    assert [count for _, count in guarded] == [2]
    locked = _compute_prototypes(mixed, [False, False, True], max_prototypes=5)
    assert [count for _, count in locked] == [2, 1]

    # Fallback to overall mean when no cluster passes support guard, plus N==1 / max<=1.
    fallback = _compute_prototypes(
        np.stack([_basis(512, (0, 1.0)), _basis(512, (1, 1.0))], axis=0),
        [False, False],
        max_prototypes=5,
    )
    assert len(fallback) == 1
    assert fallback[0][1] == 2
    single = _compute_prototypes(a1.reshape(1, -1), [False], max_prototypes=5)
    assert len(single) == 1 and single[0][1] == 1
    capped = _compute_prototypes(vectors, [False] * 5, max_prototypes=1)
    assert len(capped) == 1 and capped[0][1] == 5

    # Zero-norm vector must not cause duplicate seeds or hide distinct real prototypes.
    zero_vec = np.zeros(512, dtype=np.float32)
    with_zero = np.stack([a1, a2, zero_vec, b1, b2], axis=0)
    zero_protos = _compute_prototypes(with_zero, [False] * 5, max_prototypes=5)
    assert [count for _, count in zero_protos] == [2, 2]
    for proto, _ in zero_protos:
        assert float(np.linalg.norm(proto)) == pytest.approx(1.0, abs=1e-5)

    all_zero = np.zeros((2, 512), dtype=np.float32)
    all_zero_protos = _compute_prototypes(all_zero, [False, False], max_prototypes=5)
    assert len(all_zero_protos) == 1 and all_zero_protos[0][1] == 2


def test_multi_prototype_matching_distinct_person_margin_and_fallback(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    try:
        alice = people_repo.create_person("Alice", centroid=_basis(512, (0, 1.0)))
        bob = people_repo.create_person("Bob", centroid=_basis(512, (1, 1.0)))

        def _det(uid: str, embedding: np.ndarray, **kwargs: object) -> int:
            media_id = _make_media(media_repo, uid)
            return people_repo.add_detection(
                media_id=media_id,
                bbox=(0.1, 0.1, 0.2, 0.2),
                confidence=0.99,
                embedding=embedding,
                **kwargs,  # type: ignore[arg-type]
            ).id

        # Alice has 6 older appearances and 1 manual-locked younger appearance.
        for i in range(6):
            _det(f"alice-old-{i}", _basis(512, (0, 1.0)), person_id=alice.id)
        _det(
            "alice-young",
            _basis(512, (3, 1.0)),
            person_id=alice.id,
            manual_lock=True,
        )
        centroid = clustering.recompute_person_centroid(alice.id)
        assert centroid is not None
        # Overall mean is far from the younger prototype (dot < 0.62).
        assert float(np.dot(centroid, _basis(512, (3, 1.0)))) < 0.62
        prototypes = people_repo.list_prototypes_for_person(alice.id)
        assert len(prototypes) == 2
        assert [count for _, count in prototypes] == [6, 1]
        assert people_repo.count_prototypes_by_person() == {alice.id: 2}

        # Younger appearance matches Alice's second prototype despite mean-centroid miss,
        # and the sibling prototype never counts as the second-best distinct Person.
        young_query = _basis(512, (3, 0.99), (20, 0.05))
        assert clustering.match_embedding(young_query) == alice.id

        # Bob has no prototype rows yet: matching falls back to his stored centroid.
        dave = people_repo.create_person("Dave", centroid=_basis(512, (8, 1.0)))
        assert people_repo.list_prototypes_for_person(dave.id) == []
        assert clustering.match_embedding(_basis(512, (8, 0.99), (21, 0.05))) == dave.id

        # Retroactive matching uses vectorized per-person max and pulls young face into Alice.
        young_unassigned = _det("young-unassigned", young_query)
        dave_unassigned = _det("dave-unassigned", _basis(512, (8, 0.99), (22, 0.05)))
        pulled = clustering.retroactive_match_unassigned()
        assert pulled == 2
        assert people_repo.get_detection(young_unassigned).person_id == alice.id
        assert people_repo.get_detection(dave_unassigned).person_id == dave.id

        # Look-alike Person Carol (near the same younger prototype) blocks assignment by margin.
        carol = people_repo.create_person(
            "Carol", centroid=_basis(512, (3, 0.99), (9, 0.1))
        )
        ambiguous = _det("ambiguous-young", _basis(512, (3, 1.0)))
        assert clustering.match_embedding(_basis(512, (3, 1.0))) is None
        assert clustering.retroactive_match_unassigned() == 0
        assert people_repo.get_detection(ambiguous).person_id is None
        assert people_repo.get_person(carol.id) is not None
        # A face close to Bob's distinct centroid still matches Bob cleanly.
        bob_unassigned = _det("bob-unassigned", _basis(512, (1, 0.99), (23, 0.05)))
        assert clustering.retroactive_match_unassigned() == 1
        assert people_repo.get_detection(bob_unassigned).person_id == bob.id

        # Sibling-prototype-within-margin: Eve has two prototypes separated past 0.80,
        # and the query sits symmetrically between both (< 0.05 margin between siblings)
        # while every other Person scores far below. Must assign to Eve.
        eve = people_repo.create_person("Eve")
        p_eve_a = _basis(512, (30, 0.72), (31, 0.69))
        p_eve_b = _basis(512, (30, 0.72), (31, -0.69))
        people_repo.replace_person_prototypes(eve.id, [(p_eve_a, 2), (p_eve_b, 2)])
        between_eve = _basis(512, (30, 1.0))
        assert abs(float(np.dot(between_eve, p_eve_a)) - float(np.dot(between_eve, p_eve_b))) < 0.05
        assert float(np.dot(between_eve, p_eve_a)) >= 0.62
        assert clustering.match_embedding(between_eve) == eve.id
        eve_det = _det("eve-between", between_eve)
        assert clustering.retroactive_match_unassigned() == 1
        assert people_repo.get_detection(eve_det).person_id == eve.id

        # Removing all active detections from a Person purges stale prototypes (prototype_count == 0).
        solo = people_repo.create_person("Solo")
        solo_media = _make_media(media_repo, "solo-photo")
        solo_det = people_repo.add_detection(
            media_id=solo_media,
            bbox=(0.1, 0.1, 0.2, 0.2),
            confidence=0.99,
            embedding=_basis(512, (40, 1.0)),
            person_id=solo.id,
        )
        clustering.recompute_person_centroid(solo.id)
        assert len(people_repo.list_prototypes_for_person(solo.id)) == 1
        people_repo.assign_detection_to_cluster(
            solo_det.id,
            people_repo.create_cluster().id,
            clear_person=True,
            manual_lock=True,
        )
        clustering.recompute_person_centroid(solo.id)
        assert people_repo.list_prototypes_for_person(solo.id) == []
        assert people_repo.count_prototypes_by_person().get(solo.id, 0) == 0

        # Batch auto-assignment (manual_lock=False) must never overwrite manual_lock or ignored rows.
        locked_guard = _det(
            "guard-locked",
            _basis(512, (41, 1.0)),
            person_id=bob.id,
            manual_lock=True,
        )
        ignored_guard = _det(
            "guard-ignored",
            _basis(512, (42, 1.0)),
            ignored=True,
        )
        people_repo.assign_detections_to_people_batch(
            [(locked_guard, alice.id), (ignored_guard, alice.id)],
            manual_lock=False,
        )
        assert people_repo.get_detection(locked_guard).person_id == bob.id
        assert people_repo.get_detection(locked_guard).manual_lock is True
        assert people_repo.get_detection(ignored_guard).person_id is None
        assert people_repo.get_detection(ignored_guard).ignored is True
    finally:
        db.close()


@pytest.mark.asyncio
async def test_rematch_api_rebuilds_prototypes_and_preserves_overrides(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings)
    app = create_app(ctx, start_scheduler=False)
    try:
        media_repo = ctx.media_repo
        people_repo = ctx.people_repo
        alice = people_repo.create_person("Alice", centroid=_basis(512, (0, 1.0)))
        bob = people_repo.create_person("Bob", centroid=_basis(512, (1, 1.0)))

        def _det(uid: str, embedding: np.ndarray, **kwargs: object) -> int:
            media_id = _make_media(media_repo, uid)
            return people_repo.add_detection(
                media_id=media_id,
                bbox=(0.1, 0.1, 0.2, 0.2),
                confidence=0.99,
                embedding=embedding,
                **kwargs,  # type: ignore[arg-type]
            ).id

        for i in range(2):
            _det(f"alice-old-{i}", _basis(512, (0, 1.0)), person_id=alice.id)
        _det(
            "alice-young",
            _basis(512, (3, 1.0)),
            person_id=alice.id,
            manual_lock=True,
        )
        for i in range(2):
            _det(f"bob-{i}", _basis(512, (1, 1.0)), person_id=bob.id)

        ready = _det("alice-ready", _basis(512, (3, 0.99), (4, 0.05)))
        for idx in range(3):
            _det(f"clusterable-{idx}", _basis(512, (7, 1.0), (15, 0.01 * idx)))
        locked_bob = _det(
            "locked-bob",
            _basis(512, (1, 0.99), (4, 0.05)),
            person_id=bob.id,
            manual_lock=True,
        )
        ignored_cluster = people_repo.create_cluster()
        ignored = _det(
            "ignored-face",
            _basis(512, (3, 1.0)),
            cluster_id=ignored_cluster.id,
            ignored=True,
        )
        people_repo.set_cluster_ignored(ignored_cluster.id, True)
        ignored_locked = _det(
            "ignored-locked",
            _basis(512, (3, 1.0)),
            person_id=alice.id,
            manual_lock=True,
            ignored=True,
        )

        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 54000)),
                base_url="http://127.0.0.1:8787",
            ) as client,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.55", 54001)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            assert (await lan.post("/api/v1/people/rematch")).status_code == 401
            before = (await client.get("/api/v1/people")).json()
            assert all("prototype_count" in person for person in before["people"])
            assert all(person["prototype_count"] == 0 for person in before["people"])

            res = await client.post("/api/v1/people/rematch")
            assert res.status_code == 200
            body = res.json()
            assert body["people_updated"] == 2
            assert body["matched_faces"] == 1
            assert body["new_clusters"] == 1
            assert body["remaining_unassigned"] == 3

            after = (await client.get("/api/v1/people")).json()
            counts = {person["name"]: person["prototype_count"] for person in after["people"]}
            assert counts["Alice"] == 2
            assert counts["Bob"] == 1

        assert people_repo.get_detection(ready).person_id == alice.id
        assert people_repo.get_detection(ready).manual_lock is False
        assert people_repo.get_detection(locked_bob).person_id == bob.id
        assert people_repo.get_detection(locked_bob).manual_lock is True
        assert people_repo.get_detection(ignored).ignored is True
        assert people_repo.get_detection(ignored).person_id is None
        assert people_repo.get_detection(ignored).cluster_id == ignored_cluster.id
        assert people_repo.get_detection(ignored_locked).person_id == alice.id
        assert people_repo.get_detection(ignored_locked).manual_lock is True
        assert people_repo.get_detection(ignored_locked).ignored is True
        assert people_repo.list_people()[0].centroid is not None
        # Service path returns the same summary shape.
        svc = PeopleService(
            db=ctx.db, clustering=ctx.clustering, face_crops_dir=tmp_path / "crops"
        )
        summary = svc.rematch_unassigned_faces()
        assert set(summary) == {
            "people_updated",
            "matched_faces",
            "new_clusters",
            "remaining_unassigned",
        }
    finally:
        ctx.close()


def test_video_thumbnail_indexing_semantics_missing_files_and_semantic_search(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)
    thumbs = tmp_path / "thumbs"
    thumbs.mkdir()
    crops = tmp_path / "crops"

    photo_thumb = _save_webp(thumbs / "photo.webp", (10, 20, 30))
    video_thumb = _save_webp(thumbs / "video.webp", (40, 50, 60))
    skipped_video_thumb = _save_webp(thumbs / "skipped.webp", (70, 80, 90))

    photo = media_repo.upsert(
        uid="photo-1",
        media_type="photo",
        filename="photo.jpg",
        captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(photo_thumb),
        thumbnail_variant="type2",
    )
    video = media_repo.upsert(
        uid="video-1",
        media_type="video",
        filename="video.mp4",
        captured_at="2024-06-02T00:00:00+00:00",
        thumbnail_path=str(video_thumb),
        thumbnail_variant="type1",
    )
    missing_video = media_repo.upsert(
        uid="video-missing",
        media_type="video",
        filename="missing.mp4",
        captured_at="2024-06-03T00:00:00+00:00",
        thumbnail_path=str(thumbs / "does-not-exist.webp"),
        thumbnail_variant="type1",
    )
    no_thumb_video = media_repo.upsert(
        uid="video-nothumb",
        media_type="video",
        filename="nothumb.mp4",
        captured_at="2024-06-04T00:00:00+00:00",
    )

    beach_vec = _basis(768, (0, 1.0))
    embedder = _FixedEmbedder(
        image_vectors={
            str(photo_thumb): _basis(768, (1, 1.0)),
            str(video_thumb): beach_vec,
            str(skipped_video_thumb): beach_vec,
        },
        query_vectors={"beach": beach_vec},
    )
    face_analyzer = _SpyFaceAnalyzer()
    ocr_engine = _SpyOcrEngine()
    indexer = VisualIndexer(
        db=db,
        embedder=embedder,  # type: ignore[arg-type]
        face_analyzer=face_analyzer,  # type: ignore[arg-type]
        clustering=FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3),
        face_crops_dir=crops,
        model_version=MODEL_VERSION,
        ocr_engine=ocr_engine,  # type: ignore[arg-type]
        ocr_enabled=True,
    )

    first = indexer.index_pending_batch(limit=20)
    assert first.indexed == 2
    assert first.skipped == 1
    assert first.failed == 1
    assert face_analyzer.calls == [str(video_thumb), str(photo_thumb)]
    assert media_repo.get_by_id(photo.id).indexed_status == "indexed"
    assert media_repo.get_by_id(video.id).indexed_status == "indexed"
    assert media_repo.get_by_id(video.id).indexed_model_version == MODEL_VERSION
    assert media_repo.get_by_id(video.id).indexed_model_version == (
        "embeddinggemma2-440m+buffalo_l"
    )
    assert vec_repo.get_media_embeddings([video.id])[video.id].shape == (768,)
    assert media_repo.get_by_id(missing_video.id).indexed_status == "failed"
    assert "Thumbnail not found" in (media_repo.get_by_id(missing_video.id).indexed_error or "")
    assert media_repo.get_by_id(no_thumb_video.id).indexed_status == "skipped"

    # Missing-file and no-thumbnail videos are never picked up again (no infinite loop).
    second = indexer.index_pending_batch(limit=20)
    assert second.indexed == 0
    assert second.skipped == 0
    assert second.failed == 0
    assert face_analyzer.calls == [str(video_thumb), str(photo_thumb)]

    # OCR only runs on photos, never video thumbnails.
    ocr_result = indexer.index_pending_ocr_batch(limit=10)
    assert ocr_result.processed == 1
    assert ocr_engine.calls == [str(photo_thumb)]

    # Previously skipped video with thumbnail is picked up without re-indexing the photo.
    skipped_video = media_repo.upsert(
        uid="video-skipped",
        media_type="video",
        filename="skipped.mp4",
        captured_at="2024-06-05T00:00:00+00:00",
        thumbnail_path=str(skipped_video_thumb),
        thumbnail_variant="type1",
    )
    media_repo.mark_skipped(skipped_video.id, model_version=MODEL_VERSION)
    before_photo = media_repo.get_by_id(photo.id)
    third = indexer.index_pending_batch(limit=20)
    assert third.indexed == 1
    assert media_repo.get_by_id(skipped_video.id).indexed_status == "indexed"
    assert vec_repo.get_media_embeddings([skipped_video.id])[skipped_video.id].shape == (768,)
    assert face_analyzer.calls == [
        str(video_thumb),
        str(photo_thumb),
        str(skipped_video_thumb),
    ]
    after_photo = media_repo.get_by_id(photo.id)
    assert after_photo.synced_at == before_photo.synced_at
    assert after_photo.indexed_status == "indexed"

    # Disabled video indexing marks pending videos skipped and leaves them unembedded.
    disabled_video_thumb = _save_webp(thumbs / "disabled.webp", (1, 2, 3))
    disabled_video = media_repo.upsert(
        uid="video-disabled",
        media_type="video",
        filename="disabled.mp4",
        captured_at="2024-06-06T00:00:00+00:00",
        thumbnail_path=str(disabled_video_thumb),
        thumbnail_variant="type1",
    )
    disabled_indexer = VisualIndexer(
        db=db,
        embedder=embedder,  # type: ignore[arg-type]
        face_analyzer=face_analyzer,  # type: ignore[arg-type]
        clustering=FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3),
        face_crops_dir=crops,
        model_version=MODEL_VERSION,
        index_video_thumbnails=False,
    )
    disabled_batch = disabled_indexer.index_pending_batch(limit=20)
    assert disabled_batch.skipped == 1
    assert media_repo.get_by_id(disabled_video.id).indexed_status == "skipped"
    assert disabled_video.id not in vec_repo.get_media_embeddings([disabled_video.id])
    assert disabled_indexer.index_pending_batch(limit=20).skipped == 0

    # Counts helper tracks active items and skipped-with-thumbnails separately.
    media_repo.soft_delete("video-1")
    counts = media_repo.get_index_counts()
    assert counts["video"]["indexed"] == 1
    assert counts["video"]["skipped"] == 2
    assert counts["video"]["failed"] == 1
    assert counts["photo"]["indexed"] == 1
    assert counts["videos_with_thumbnails_skipped"] == 1

    # Semantic search with a video media-type filter returns thumbnail-indexed videos.
    search_engine = HybridSearchEngine(db=db, embedder=embedder)  # type: ignore[arg-type]
    hits = search_engine.search("beach", filters=SearchFilters(media_type="video"))
    assert all(hit.item.media_type == "video" for hit in hits.results)
    assert [hit.item.uid for hit in hits.results] == ["video-skipped"]
    assert all((hit.score or 0.0) > 0.99 for hit in hits.results)
    db.close()


@pytest.mark.asyncio
async def test_index_status_and_run_endpoints(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings)
    app = create_app(ctx, start_scheduler=False)
    try:
        photo_thumb = _save_webp(tmp_path / "already.webp", (50, 60, 70))
        already_photo = ctx.media_repo.upsert(
            uid="photo-already",
            media_type="photo",
            filename="already.jpg",
            captured_at="2024-06-01T00:00:00+00:00",
            thumbnail_path=str(photo_thumb),
            thumbnail_variant="type2",
        )
        ctx.media_repo.mark_indexed(already_photo.id, model_version=MODEL_VERSION)
        thumb = _save_webp(tmp_path / "clip.webp", (20, 30, 40))
        skipped_clip = ctx.media_repo.upsert(
            uid="clip-1",
            media_type="video",
            filename="clip.mp4",
            captured_at="2024-06-01T00:00:00+00:00",
            thumbnail_path=str(thumb),
            thumbnail_variant="type1",
        )
        ctx.media_repo.mark_skipped(skipped_clip.id, model_version=MODEL_VERSION)
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 55000)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.60", 55001)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            status_res = await local.get("/api/v1/index/status")
            assert status_res.status_code == 200
            status = status_res.json()
            assert status["model_version"] == MODEL_VERSION
            assert status["index_video_thumbnails"] is True
            assert status["counts"]["video"]["skipped"] == 1
            assert status["counts"]["videos_with_thumbnails_skipped"] == 1
            assert status["counts"]["photo"]["indexed"] == 1

            run_res = await local.post("/api/v1/index/run?limit=10")
            assert run_res.status_code == 200
            run_body = run_res.json()
            assert run_body["index"]["indexed"] == 1
            assert run_body["index"]["failed"] == 0
            assert run_body["counts"]["video"]["indexed"] == 1
            assert run_body["counts"]["videos_with_thumbnails_skipped"] == 0
            assert run_body["counts"]["photo"]["indexed"] == 1

            assert (await local.post("/api/v1/index/run?limit=0")).status_code == 422
            assert (await local.post("/api/v1/index/run?limit=2001")).status_code == 422
            assert (await lan.post("/api/v1/index/run")).status_code == 403
            assert (await lan.get("/api/v1/index/status")).status_code == 401
    finally:
        ctx.close()


def test_parse_query_from_to_date_tokens_and_search_tags(tmp_path: Path) -> None:
    parsed = parse_query("from:2024-06-01 to:2024-06-15 beach", known_people=["Alice"])
    assert parsed.date_from == "2024-06-01T00:00:00+00:00"
    assert parsed.date_to == "2024-06-15T23:59:59+00:00"
    assert parsed.semantic_text == "beach"

    upper = parse_query("FROM:2024-06-01 TO:2024-06-15 beach", known_people=["Alice"])
    assert upper.date_from == parsed.date_from
    assert upper.date_to == parsed.date_to
    assert upper.semantic_text == "beach"

    only_from = parse_query("from:2024-06-01 mountains", known_people=["Alice"])
    assert only_from.date_from == "2024-06-01T00:00:00+00:00"
    assert only_from.date_to is None
    assert only_from.semantic_text == "mountains"

    only_to = parse_query("to:2024-06-15 mountains", known_people=["Alice"])
    assert only_to.date_from is None
    assert only_to.date_to == "2024-06-15T23:59:59+00:00"
    assert only_to.semantic_text == "mountains"

    only_to_stop = parse_query("to:2024-06-15 in beach", known_people=["Alice"])
    assert only_to_stop.date_to == "2024-06-15T23:59:59+00:00"
    assert only_to_stop.semantic_text == "beach"

    repeated_meta = parse_query(
        "has:text has:text type:photo type:video from:2024-06-01 from:2024-06-05 to:2024-06-20 to:2024-06-15",
        known_people=["Alice"],
    )
    assert repeated_meta.has_text is True
    assert repeated_meta.media_type == "video"
    assert repeated_meta.date_from == "2024-06-05T00:00:00+00:00"
    assert repeated_meta.date_to == "2024-06-15T23:59:59+00:00"
    assert repeated_meta.semantic_text == ""

    invalid = parse_query("from:2024-02-30 beach", known_people=["Alice"])
    assert invalid.date_from is None
    assert invalid.date_to is None
    assert invalid.semantic_text == "beach"
    invalid_to = parse_query("to:2023-04-31 beach", known_people=["Alice"])
    assert invalid_to.date_from is None
    assert invalid_to.date_to is None
    assert invalid_to.semantic_text == "beach"

    combined = parse_query(
        "Alice from:2024-06-01 to:2024-06-15 every Sunday",
        known_people=["Alice"],
    )
    assert combined.person_names == ["Alice"]
    assert combined.date_from == "2024-06-01T00:00:00+00:00"
    assert combined.date_to == "2024-06-15T23:59:59+00:00"
    assert combined.weekdays == [0]
    assert combined.semantic_text == ""

    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    try:
        media_repo.upsert(
            uid="tag-1",
            media_type="photo",
            filename="one.jpg",
            captured_at="2024-06-01T00:00:00+00:00",
            proton_tags=["favorites", "selfies"],
        )
        media_repo.upsert(
            uid="tag-2",
            media_type="photo",
            filename="two.jpg",
            captured_at="2024-06-02T00:00:00+00:00",
            proton_tags=["favorites"],
        )
        media_repo.upsert(
            uid="tag-3",
            media_type="photo",
            filename="three.jpg",
            captured_at="2024-06-03T00:00:00+00:00",
            proton_tags=["screenshots", "favorites"],
        )
        media_repo.soft_delete("tag-3")
        media_repo.upsert(
            uid="tag-4",
            media_type="video",
            filename="four.mp4",
            captured_at="2024-06-04T00:00:00+00:00",
            proton_tags=["motion_photos"],
        )
        assert media_repo.list_tag_counts() == [
            {"tag": "favorites", "count": 2},
            {"tag": "motion_photos", "count": 1},
            {"tag": "selfies", "count": 1},
        ]
    finally:
        db.close()


@pytest.mark.asyncio
async def test_search_tags_api_excludes_soft_deleted_items(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    ctx = HubContext.from_settings(settings)
    app = create_app(ctx, start_scheduler=False)
    try:
        ctx.media_repo.upsert(
            uid="api-tag-1",
            media_type="photo",
            filename="a.jpg",
            captured_at="2024-06-01T00:00:00+00:00",
            proton_tags=["favorites", "selfies"],
        )
        ctx.media_repo.upsert(
            uid="api-tag-2",
            media_type="photo",
            filename="b.jpg",
            captured_at="2024-06-02T00:00:00+00:00",
            proton_tags=["favorites"],
        )
        ctx.media_repo.upsert(
            uid="api-tag-3",
            media_type="photo",
            filename="c.jpg",
            captured_at="2024-06-03T00:00:00+00:00",
            proton_tags=["screenshots"],
        )
        ctx.media_repo.soft_delete("api-tag-3")
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 56000)),
                base_url="http://127.0.0.1:8787",
            ) as local,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("192.168.1.61", 56001)),
                base_url="http://192.168.1.10:8787",
            ) as lan,
        ):
            res = await local.get("/api/v1/search/tags")
            assert res.status_code == 200
            assert res.json() == {
                "tags": [
                    {"tag": "favorites", "count": 2},
                    {"tag": "selfies", "count": 1},
                ]
            }
            assert (await lan.get("/api/v1/search/tags")).status_code == 401
    finally:
        ctx.close()
