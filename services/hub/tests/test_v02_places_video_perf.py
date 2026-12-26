from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.config import HubSettings
from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    GroupingRepository,
    MediaRepository,
    PeopleRepository,
    VectorRepository,
)
from proton_photo_hub.grouping.collections import CollectionService
from proton_photo_hub.grouping.events import EventService
from proton_photo_hub.grouping.people import PeopleService
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.embeddings import (
    EmbeddingGemma2Embedder,
    StubSemanticEmbedder,
)
from proton_photo_hub.ml.faces import DetectedFace
from proton_photo_hub.ml.indexer import VisualIndexer
from proton_photo_hub.ml.places import (
    OfflinePlaceResolver,
    PlaceResult,
    format_place_label,
)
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


class _SyntheticSource:
    source_key = "synthetic"

    def open_original(self, uid: str) -> BytesIO:
        return BytesIO(f"original-bytes-{uid}".encode())

    def get_auth_status(self) -> dict[str, object]:
        return {"authenticated": True}

    def start_login(self) -> dict[str, object]:
        return {"authenticated": True}

    def sync_timeline(self, cursor: str | None, limit: int):  # pragma: no cover
        raise NotImplementedError

    def fetch_thumbnail(self, uid: str):  # pragma: no cover
        return None


@pytest.fixture
def hub_context(tmp_path: Path):
    photos = tmp_path / "photos"
    photos.mkdir()
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
        event_gap_hours=12.0,
        event_min_items=3,
    )
    ctx = HubContext.from_settings(settings, source=_SyntheticSource())  # type: ignore[arg-type]
    try:
        yield ctx
    finally:
        ctx.close()


def test_migration_v6_columns_indexes_and_place_label(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    try:
        db.migrate()
        cols = {
            row[1]: row for row in db.connection.execute("PRAGMA table_info(media_items)").fetchall()
        }
        for name in (
            "place_city",
            "place_region",
            "place_country",
            "place_resolved",
            "video_faces_checked",
        ):
            assert name in cols
        indexes = {
            row[0]
            for row in db.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert {
            "idx_media_items_place_resolved",
            "idx_media_items_place_lookup",
            "idx_media_items_type_captured",
            "idx_media_items_video_faces",
        }.issubset(indexes)
        config = HubSettings(_env_file=None)
        assert config.index_model_version == MODEL_VERSION
        assert config.detect_video_faces is True
        assert config.index_batch_size == 8
    finally:
        db.close()


def test_format_place_label_rules() -> None:
    assert format_place_label("Testville", "Test Region", "Testland") == "Testville, Testland"
    assert format_place_label("Testland", "Test Region", "Testland") == "Testland"
    assert format_place_label(None, "Test Region", "Testland") == "Test Region"
    assert format_place_label(None, None, "Testland") == "Testland"
    assert format_place_label(" ", "", None) is None
    result = PlaceResult(city="Testville", region=None, country="Testland")
    assert result.place_label == "Testville, Testland"


def test_offline_place_resolver_backfill_invalid_coords_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[tuple[float, float]]] = []

    def _fake_search(coords: list[tuple[float, float]]) -> list[dict[str, str]]:
        calls.append(list(coords))
        results = []
        for lat, lon in coords:
            assert lat not in (0.0,) and lon not in (0.0,)
            results.append(
                {
                    "city": "Testville",
                    "state": "Test Region",
                    "country": "Testland",
                }
            )
        return results

    monkeypatch.setattr("proton_photo_hub.ml.places.reverse_geocode.search", _fake_search)
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    resolver = OfflinePlaceResolver(db=db)
    try:
        first = media_repo.upsert(
            uid="geo-1",
            media_type="photo",
            filename="a.jpg",
            captured_at="2024-06-01T00:00:00+00:00",
            latitude=48.13743,
            longitude=11.57549,
        )
        second = media_repo.upsert(
            uid="geo-2",
            media_type="photo",
            filename="b.jpg",
            captured_at="2024-06-01T01:00:00+00:00",
            latitude=48.1371,
            longitude=11.5752,
        )
        null_island = media_repo.upsert(
            uid="geo-null",
            media_type="photo",
            filename="c.jpg",
            captured_at="2024-06-01T02:00:00+00:00",
            latitude=0.0,
            longitude=0.0,
        )
        out_of_range = media_repo.upsert(
            uid="geo-bad",
            media_type="photo",
            filename="d.jpg",
            captured_at="2024-06-01T03:00:00+00:00",
            latitude=95.0,
            longitude=10.0,
        )
        media_repo.upsert(
            uid="geo-none",
            media_type="photo",
            filename="e.jpg",
            captured_at="2024-06-01T04:00:00+00:00",
            longitude=10.0,
        )
        assert resolver.resolve_coordinates(None, 10.0) is None
        assert resolver.resolve_coordinates(float("nan"), 10.0) is None
        assert resolver.resolve_coordinates(float("inf"), 10.0) is None
        assert resolver.resolve_coordinates(91.0, 10.0) is None
        assert resolver.resolve_coordinates(0.0, 0.0) is None
        assert calls == []

        summary = resolver.resolve_pending_places(limit=2000)
        assert summary["processed"] == 4
        assert summary["updated"] == 2
        assert summary["events_refreshed"] is True
        assert summary["status"] == {
            "geotagged_total": 4,
            "resolved": 4,
            "pending": 0,
            "distinct_places": 1,
        }
        assert calls == [[(48.137, 11.575)]]
        assert media_repo.get_by_id(first.id).place_label == "Testville, Testland"
        assert media_repo.get_by_id(second.id).place_city == "Testville"
        for item_id in (null_island.id, out_of_range.id):
            item = media_repo.get_by_id(item_id)
            assert item.place_resolved is True
            assert item.place_city is None
            assert item.place_region is None
            assert item.place_country is None

        # Rounded-coordinate cache serves repeated burst coordinates without another search.
        cached = resolver.resolve_coordinates(48.1372, 11.5751)
        assert cached == PlaceResult("Testville", "Test Region", "Testland")
        assert calls == [[(48.137, 11.575)]]
        empty = resolver.resolve_pending_places(limit=2000)
        assert empty["processed"] == 0
        assert empty["updated"] == 0
        assert empty["events_refreshed"] is False
    finally:
        db.close()


def test_event_titles_prepend_dominant_place_and_preserve_custom_title(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    events = EventService(db=db, gap_hours=12.0, min_items=3)
    try:
        created = []
        for idx, ts in enumerate(
            [
                "2024-07-12T09:00:00+00:00",
                "2024-07-12T10:00:00+00:00",
                "2024-07-12T11:00:00+00:00",
            ]
        ):
            created.append(
                media_repo.upsert(
                    uid=f"evt-{idx}",
                    media_type="photo",
                    filename=f"{idx}.jpg",
                    captured_at=ts,
                )
            )
        media_repo.bulk_update_places(
            [
                (created[0].id, "Testville", "Test Region", "Testland"),
                (created[1].id, "Testville", "Test Region", "Testland"),
                (created[2].id, None, "Fallback Region", None),
            ]
        )
        refreshed = events.refresh_events()
        assert len(refreshed) == 1
        assert refreshed[0].title.startswith("Testville · ")
        events.rename_event(refreshed[0].id, "Synthetic Lake Trip")
        media_repo.bulk_update_places([(created[2].id, "Otherton", None, "Testland")])
        after = events.refresh_events()
        assert len(after) == 1
        assert after[0].custom_title == "Synthetic Lake Trip"
        assert after[0].title.startswith("Testville · ")
    finally:
        db.close()


def test_parse_query_place_explicit_natural_and_short_tokens() -> None:
    explicit = parse_query('place:"New York" sunset', known_people=[])
    assert explicit.place_contains == "New York"
    assert explicit.semantic_text == "sunset"

    plain = parse_query("place:Berlin sunset", known_people=[])
    assert plain.place_contains == "Berlin"
    assert plain.semantic_text == "sunset"

    natural = parse_query(
        "Alex Testville 2025",
        known_people=["Alex"],
        known_places=["Testville"],
    )
    assert natural.person_names == ["Alex"]
    assert natural.place_contains == "Testville"
    assert natural.date_from == "2025-01-01T00:00:00+00:00"
    assert natural.semantic_text == ""

    scene = parse_query(
        "sunset over mountains",
        known_people=[],
        known_places=["Testville", "LA"],
    )
    assert scene.place_contains is None
    assert scene.semantic_text == "sunset over mountains"
    short = parse_query("LA sunset", known_people=[], known_places=["LA"])
    assert short.place_contains is None
    assert short.semantic_text == "LA sunset"


def test_search_place_filter_escaping_smart_collection_and_places_endpoint(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    group_repo = GroupingRepository(db)
    embedder = StubSemanticEmbedder(dim=768)
    engine = HybridSearchEngine(db=db, embedder=embedder)
    collections = CollectionService(db=db, search_engine=engine)
    try:
        photo = media_repo.upsert(
            uid="place-photo",
            media_type="photo",
            filename="p.jpg",
            captured_at="2024-06-02T00:00:00+00:00",
        )
        video = media_repo.upsert(
            uid="place-video",
            media_type="video",
            filename="v.mp4",
            captured_at="2024-06-01T00:00:00+00:00",
        )
        other = media_repo.upsert(
            uid="place-other",
            media_type="photo",
            filename="o.jpg",
            captured_at="2024-06-03T00:00:00+00:00",
        )
        percent = media_repo.upsert(
            uid="place-percent",
            media_type="photo",
            filename="pct.jpg",
            captured_at="2024-06-04T00:00:00+00:00",
        )
        plain_number = media_repo.upsert(
            uid="place-number",
            media_type="photo",
            filename="num.jpg",
            captured_at="2024-06-05T00:00:00+00:00",
        )
        deleted = media_repo.upsert(
            uid="place-deleted",
            media_type="photo",
            filename="d.jpg",
            captured_at="2024-06-06T00:00:00+00:00",
        )
        media_repo.bulk_update_places(
            [
                (photo.id, "Testville", "Test Region", "Testland"),
                (video.id, "Testville", "Test Region", "Testland"),
                (other.id, "Otherton", None, "Testland"),
                (percent.id, "100% Beach", None, "Testland"),
                (plain_number.id, "1000 Beach", None, "Testland"),
                (deleted.id, "Testville", None, "Testland"),
            ]
        )
        media_repo.soft_delete("place-deleted")
        alex = people_repo.create_person("Alex", centroid=_basis(512, (0, 1.0)))
        for media_id in (photo.id, video.id):
            people_repo.add_detection(
                media_id=media_id,
                bbox=(0.1, 0.1, 0.2, 0.2),
                confidence=0.99,
                embedding=_basis(512, (0, 1.0)),
                person_id=alex.id,
            )

        by_place = engine.search("", filters=SearchFilters(place_contains="testville"))
        assert {hit.item.uid for hit in by_place.results} == {"place-photo", "place-video"}
        natural = engine.search("Testville")
        assert {hit.item.uid for hit in natural.results} == {"place-photo", "place-video"}
        combined = engine.search(
            "",
            filters=SearchFilters(
                place_contains="Testville", media_type="video", person_ids=[alex.id]
            ),
        )
        assert [hit.item.uid for hit in combined.results] == ["place-video"]
        literal = engine.search("", filters=SearchFilters(place_contains="100%"))
        assert [hit.item.uid for hit in literal.results] == ["place-percent"]
        by_label = engine.search(
            "", filters=SearchFilters(place_contains="Testville, Testland")
        )
        assert {hit.item.uid for hit in by_label.results} == {"place-photo", "place-video"}
        disambiguated = engine.search(
            "", filters=SearchFilters(place_contains="Otherton, Testland")
        )
        assert [hit.item.uid for hit in disambiguated.results] == ["place-other"]
        wrong_country = engine.search(
            "", filters=SearchFilters(place_contains="Testville, Wrongland")
        )
        assert wrong_country.results == []
        explicit_label = engine.search('place:"Testville, Testland"')
        assert {hit.item.uid for hit in explicit_label.results} == {
            "place-photo",
            "place-video",
        }
        known_places = media_repo.list_known_place_names()
        assert "Testville, Testland" in known_places
        assert "Otherton, Testland" in known_places
        parsed_label = parse_query(
            "Testville, Testland sunset",
            known_people=[],
            known_places=known_places,
        )
        assert parsed_label.place_contains == "Testville, Testland"
        assert parsed_label.semantic_text == "sunset"

        smart = group_repo.create_collection(
            "Testville Smart", kind="smart", smart_query="Testville"
        )
        assert {item.uid for item in collections.get_collection_items(smart.id)} == {
            "place-photo",
            "place-video",
        }
        assert media_repo.list_place_counts() == [
            {
                "label": "Testville, Testland",
                "city": "Testville",
                "country": "Testland",
                "count": 2,
            },
            {
                "label": "100% Beach, Testland",
                "city": "100% Beach",
                "country": "Testland",
                "count": 1,
            },
            {
                "label": "1000 Beach, Testland",
                "city": "1000 Beach",
                "country": "Testland",
                "count": 1,
            },
            {
                "label": "Otherton, Testland",
                "city": "Otherton",
                "country": "Testland",
                "count": 1,
            },
        ]
    finally:
        db.close()


def test_stub_and_real_embed_images_batch_pooling_and_fallback(tmp_path: Path) -> None:
    images = []
    for index, color in enumerate([(10, 20, 30), (40, 50, 60)]):
        path = tmp_path / f"batch-{index}.webp"
        Image.new("RGB", (32, 32), color=color).save(path, format="WEBP")
        images.append(path)

    stub = StubSemanticEmbedder(dim=16)
    vectors = stub.embed_images(images)
    assert len(vectors) == 2
    assert all(vec.shape == (16,) for vec in vectors)
    assert all(abs(float(np.linalg.norm(vec)) - 1.0) < 1e-5 for vec in vectors)
    assert stub.embed_images([]) == []

    class _FakeProcessor:
        def __call__(self, *, images, return_tensors: str) -> dict[str, np.ndarray]:
            assert return_tensors == "pt"
            batch = len(images)
            data = np.arange(batch * 3 * 4, dtype=np.float32).reshape(batch, 3, 4) + 1.0
            mask = np.ones((batch, 3), dtype=np.float32)
            mask[:, 2] = 0.0
            return {"hidden": data, "attention_mask": mask}

    class _FakeModel:
        processor = _FakeProcessor()

        def __call__(self, **inputs: object) -> dict[str, np.ndarray]:
            return {"last_hidden_state": inputs["hidden"]}  # type: ignore[return-value]

    encoded_batches: list[tuple[list[dict[str, object]], int]] = []

    class _FakeEncodeModel:
        def encode(
            self,
            inputs: object,
            *,
            batch_size: int,
            normalize_embeddings: bool,
            convert_to_numpy: bool,
        ) -> np.ndarray:
            assert isinstance(inputs, list) and len(inputs) == 2
            assert all(isinstance(item, dict) and set(item) == {"image"} for item in inputs)
            assert normalize_embeddings is True and convert_to_numpy is True
            encoded_batches.append((inputs, batch_size))
            return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)

    encode_embedder = EmbeddingGemma2Embedder(dim=3, device="cpu")
    encode_embedder._load = lambda: _FakeEncodeModel()  # type: ignore[method-assign]
    encode_batched = encode_embedder.embed_images(images)
    assert len(encode_batched) == 2
    assert encoded_batches and encoded_batches[0][1] == 2
    assert np.allclose(encode_batched[0], np.array([1.0, 0.0, 0.0], dtype=np.float32))
    assert np.allclose(encode_batched[1], np.array([0.0, 1.0, 0.0], dtype=np.float32))

    embedder = EmbeddingGemma2Embedder(dim=3, device="cpu")
    embedder._load = lambda: _FakeModel()  # type: ignore[method-assign]
    batched = embedder.embed_images(images)
    assert len(batched) == 2
    assert all(vec.shape == (3,) for vec in batched)
    assert all(abs(float(np.linalg.norm(vec)) - 1.0) < 1e-5 for vec in batched)
    expected_first = np.array([1.0 + 5.0, 2.0 + 6.0, 3.0 + 7.0], dtype=np.float32)
    expected_first = expected_first / np.linalg.norm(expected_first)
    assert np.allclose(batched[0], expected_first, atol=1e-6)

    fallback_embedder = EmbeddingGemma2Embedder(dim=3, device="cpu")

    class _FailingModel:
        processor = _FakeProcessor()

        def __call__(self, **inputs: object) -> dict[str, np.ndarray]:
            raise RuntimeError("simulated batch OOM")

    fallback_embedder._load = lambda: _FailingModel()  # type: ignore[method-assign]
    fallback_embedder.embed_image = (  # type: ignore[method-assign]
        lambda path: _basis(3, (0, 1.0))
    )
    fallback = fallback_embedder.embed_images(images)
    assert len(fallback) == 2
    assert all(np.allclose(vec, _basis(3, (0, 1.0))) for vec in fallback)


def test_indexer_batch_isolation_video_face_detection_and_backfill_without_reembed(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)
    people_repo = PeopleRepository(db)
    thumbs = tmp_path / "thumbs"
    thumbs.mkdir()
    crops = tmp_path / "crops"

    good_a = _save_webp(thumbs / "good-a.webp", (10, 20, 30))
    _save_webp(thumbs / "good-b.webp", (40, 50, 60))
    corrupt = thumbs / "corrupt.webp"
    corrupt.write_bytes(b"not-an-image")
    clip_thumb = _save_webp(thumbs / "clip.webp", (70, 80, 90))
    backfill_thumb = _save_webp(thumbs / "backfill.webp", (90, 80, 70))

    photo_a = media_repo.upsert(
        uid="batch-a",
        media_type="photo",
        filename="good-a.webp",
        captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(good_a),
    )
    media_repo.upsert(
        uid="batch-bad",
        media_type="photo",
        filename="corrupt.webp",
        captured_at="2024-06-02T00:00:00+00:00",
        thumbnail_path=str(corrupt),
    )
    clip = media_repo.upsert(
        uid="clip-1",
        media_type="video",
        filename="clip.webp",
        captured_at="2024-06-03T00:00:00+00:00",
        thumbnail_path=str(clip_thumb),
    )
    backfill = media_repo.upsert(
        uid="clip-existing",
        media_type="video",
        filename="backfill.webp",
        captured_at="2024-06-04T00:00:00+00:00",
        thumbnail_path=str(backfill_thumb),
    )
    vec_repo.upsert_media_embedding(backfill.id, _basis(768, (0, 1.0)))
    media_repo.mark_indexed(backfill.id, model_version=MODEL_VERSION)

    face_vec = _basis(512, (0, 1.0))
    other_face_vec = _basis(512, (1, 1.0))

    class _MappingFaceAnalyzer:
        def detect_faces(self, image_path: Path) -> list[DetectedFace]:
            if image_path.name == "clip.webp":
                return [DetectedFace((0.1, 0.1, 0.2, 0.2), 0.99, face_vec)]
            if image_path.name == "backfill.webp":
                return [DetectedFace((0.2, 0.2, 0.2, 0.2), 0.98, other_face_vec)]
            if image_path.name == "good-b.webp":
                return [DetectedFace((0.3, 0.3, 0.2, 0.2), 0.97, face_vec)]
            return []

    class _SpyEmbedder:
        dim = 768

        def __init__(self) -> None:
            self.image_calls: list[str] = []
            self.batch_calls: list[list[str]] = []

        def embed_image(self, image_path: Path) -> np.ndarray:
            self.image_calls.append(str(image_path))
            if image_path.name == "corrupt.webp":
                raise OSError("corrupt image")
            return _basis(768, (1, 1.0))

        def embed_images(self, image_paths: list[Path]) -> list[np.ndarray]:
            self.batch_calls.append([str(path) for path in image_paths])
            if any(path.name == "corrupt.webp" for path in image_paths):
                raise OSError("corrupt image in batch")
            return [_basis(768, (1, 1.0)) for _ in image_paths]

        def embed_query(self, text: str) -> np.ndarray:
            return _basis(768, (1, 1.0))

    embedder = _SpyEmbedder()
    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    indexer = VisualIndexer(
        db=db,
        embedder=embedder,  # type: ignore[arg-type]
        face_analyzer=_MappingFaceAnalyzer(),  # type: ignore[arg-type]
        clustering=clustering,
        face_crops_dir=crops,
        model_version=MODEL_VERSION,
        index_batch_size=2,
    )
    try:
        # Already-indexed video backfills faces without touching embedder or photos.
        assert media_repo.get_index_counts()["videos_pending_face_scan"] == 1
        first = indexer.index_pending_batch(limit=20)
        assert first.indexed == 2
        assert first.failed == 1
        assert embedder.batch_calls == [[str(clip_thumb), str(corrupt)], [str(good_a)]]
        assert str(corrupt) in embedder.image_calls
        assert media_repo.get_by_id(photo_a.id).indexed_status == "indexed"
        assert media_repo.get_by_id(clip.id).indexed_status == "indexed"
        clip_dets = people_repo.list_detections_for_media(clip.id)
        assert len(clip_dets) == 1
        assert clip_dets[0].crop_path is not None and Path(clip_dets[0].crop_path).exists()
        assert media_repo.get_by_id(clip.id).video_faces_checked is True
        backfill_after = media_repo.get_by_id(backfill.id)
        assert backfill_after.video_faces_checked is True
        assert backfill_after.indexed_status == "indexed"
        backfill_dets = people_repo.list_detections_for_media(backfill.id)
        assert len(backfill_dets) == 1
        # Embedder was never invoked for already-indexed backfill video.
        assert str(backfill_thumb) not in embedder.image_calls
        assert all(str(backfill_thumb) not in batch for batch in embedder.batch_calls)
        assert media_repo.get_index_counts()["videos_pending_face_scan"] == 0

        # A second run with no new pending items does not re-index photos or re-embed videos.
        before_calls = list(embedder.image_calls)
        second = indexer.index_pending_batch(limit=20)
        assert second.indexed == 0
        assert embedder.image_calls == before_calls
        assert len(people_repo.list_detections_for_media(backfill.id)) == 1
    finally:
        db.close()


def test_video_face_detection_toggle_keeps_unchecked_for_later_backfill(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)
    people_repo = PeopleRepository(db)
    thumbs = tmp_path / "thumbs"
    thumbs.mkdir()
    clip_thumb = _save_webp(thumbs / "toggle.webp", (12, 34, 56))
    video = media_repo.upsert(
        uid="toggle-video",
        media_type="video",
        filename="toggle.mp4",
        captured_at="2024-06-01T00:00:00+00:00",
        thumbnail_path=str(clip_thumb),
    )
    analyzer_calls: list[str] = []

    class _Analyzer:
        def detect_faces(self, image_path: Path) -> list[DetectedFace]:
            analyzer_calls.append(str(image_path))
            return [DetectedFace((0.1, 0.1, 0.2, 0.2), 0.99, _basis(512, (0, 1.0)))]

    embed_calls: list[str] = []

    class _Embedder:
        dim = 768

        def embed_image(self, image_path: Path) -> np.ndarray:
            embed_calls.append(str(image_path))
            return _basis(768, (0, 1.0))

        def embed_query(self, text: str) -> np.ndarray:
            return _basis(768, (0, 1.0))

    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    disabled = VisualIndexer(
        db=db,
        embedder=_Embedder(),  # type: ignore[arg-type]
        face_analyzer=_Analyzer(),  # type: ignore[arg-type]
        clustering=clustering,
        face_crops_dir=tmp_path / "crops",
        model_version=MODEL_VERSION,
        detect_video_faces=False,
    )
    try:
        result = disabled.index_pending_batch(limit=10)
        assert result.indexed == 1
        assert analyzer_calls == []
        assert media_repo.get_by_id(video.id).video_faces_checked is False
        assert people_repo.list_detections_for_media(video.id) == []
        assert vec_repo.get_media_embeddings([video.id])

        enabled = VisualIndexer(
            db=db,
            embedder=_Embedder(),  # type: ignore[arg-type]
            face_analyzer=_Analyzer(),  # type: ignore[arg-type]
            clustering=clustering,
            face_crops_dir=tmp_path / "crops",
            model_version=MODEL_VERSION,
            detect_video_faces=True,
        )
        embed_calls_before = list(embed_calls)
        backfill = enabled.index_pending_batch(limit=10)
        assert backfill.indexed == 0
        assert analyzer_calls == [str(clip_thumb)]
        assert embed_calls == embed_calls_before
        assert media_repo.get_by_id(video.id).video_faces_checked is True
        assert len(people_repo.list_detections_for_media(video.id)) == 1
    finally:
        db.close()


@pytest.mark.asyncio
async def test_daily_driver_media_routes_years_memories_similar_download_and_cache(
    hub_context: HubContext,
) -> None:
    ctx = hub_context
    media_repo = ctx.media_repo
    vec_repo = VectorRepository(ctx.db)
    current_year = datetime.now(UTC).year
    thumb_a = _save_webp(ctx.settings.data_dir / "thumb-a.webp", (10, 20, 30))
    thumb_b = _save_webp(ctx.settings.data_dir / "thumb-b.webp", (31, 41, 51))
    media_repo.upsert(
        uid="years-2025-a",
        media_type="photo",
        filename="a.jpg",
        captured_at="2025-07-12T10:00:00+00:00",
    )
    media_repo.upsert(
        uid="years-2025-b",
        media_type="video",
        filename="b.mp4",
        captured_at="2025-07-13T10:00:00+00:00",
    )
    media_repo.upsert(
        uid="years-2024-a",
        media_type="photo",
        filename="c.jpg",
        captured_at="2024-07-12T10:00:00+00:00",
    )
    media_repo.upsert(
        uid="years-current",
        media_type="photo",
        filename="d.jpg",
        captured_at=f"{current_year:04d}-07-12T10:00:00+00:00",
    )
    media_repo.upsert(
        uid="years-deleted",
        media_type="photo",
        filename="e.jpg",
        captured_at="2023-07-12T10:00:00+00:00",
    )
    media_repo.soft_delete("years-deleted")

    source = media_repo.upsert(
        uid="similar-source",
        media_type="photo",
        filename="source.jpg",
        captured_at="2024-05-01T00:00:00+00:00",
        thumbnail_path=str(thumb_a),
    )
    neighbor = media_repo.upsert(
        uid="similar-neighbor",
        media_type="photo",
        filename="neighbor.jpg",
        captured_at="2024-05-02T00:00:00+00:00",
        thumbnail_path=str(thumb_b),
    )
    deleted_neighbor = media_repo.upsert(
        uid="similar-deleted",
        media_type="photo",
        filename="deleted.jpg",
        captured_at="2024-05-03T00:00:00+00:00",
    )
    far_item = media_repo.upsert(
        uid="similar-far",
        media_type="photo",
        filename="far.jpg",
        captured_at="2024-05-03T12:00:00+00:00",
    )
    media_repo.upsert(
        uid="similar-missing-vector",
        media_type="photo",
        filename="no-vector.jpg",
        captured_at="2024-05-04T00:00:00+00:00",
    )
    media_repo.upsert(
        uid="original-photo",
        media_type="photo",
        filename="café_sample.jpg",
        mime_type="image/jpeg",
        captured_at="2024-05-05T00:00:00+00:00",
    )
    vec_repo.upsert_media_embedding(source.id, _basis(768, (0, 1.0)))
    vec_repo.upsert_media_embedding(neighbor.id, _basis(768, (0, 1.0)))
    vec_repo.upsert_media_embedding(far_item.id, _basis(768, (1, 1.0)))
    vec_repo.upsert_media_embedding(deleted_neighbor.id, _basis(768, (0, 1.0)))
    media_repo.soft_delete("similar-deleted")

    # Cluster face inspection fixture with a real crop source thumbnail.
    people_repo = ctx.people_repo
    cluster = people_repo.create_cluster()
    media_with_faces = media_repo.upsert(
        uid="faces-media",
        media_type="photo",
        filename="faces.jpg",
        captured_at="2024-05-06T00:00:00+00:00",
        thumbnail_path=str(thumb_a),
    ).id
    first_det = people_repo.add_detection(
        media_id=media_with_faces,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, (0, 1.0)),
        cluster_id=cluster.id,
    )
    second_det = people_repo.add_detection(
        media_id=media_with_faces,
        bbox=(0.4, 0.4, 0.2, 0.2),
        confidence=0.95,
        embedding=_basis(512, (0, 0.99), (3, 0.1)),
        cluster_id=cluster.id,
    )
    other_media = media_repo.upsert(
        uid="assign-media",
        media_type="photo",
        filename="assign.jpg",
        captured_at="2024-05-07T00:00:00+00:00",
    ).id
    assign_cluster = people_repo.create_cluster()
    assign_one = people_repo.add_detection(
        media_id=other_media,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, (1, 1.0)),
        cluster_id=assign_cluster.id,
    )
    assign_two = people_repo.add_detection(
        media_id=other_media,
        bbox=(0.3, 0.3, 0.2, 0.2),
        confidence=0.98,
        embedding=_basis(512, (1, 0.98), (4, 0.1)),
        cluster_id=assign_cluster.id,
    )
    ignore_cluster = people_repo.create_cluster()
    ignore_one = people_repo.add_detection(
        media_id=other_media,
        bbox=(0.5, 0.5, 0.2, 0.2),
        confidence=0.97,
        embedding=_basis(512, (2, 1.0)),
        cluster_id=ignore_cluster.id,
    )
    ignore_two = people_repo.add_detection(
        media_id=other_media,
        bbox=(0.6, 0.6, 0.2, 0.2),
        confidence=0.96,
        embedding=_basis(512, (2, 0.99), (5, 0.1)),
        cluster_id=ignore_cluster.id,
    )

    app = create_app(ctx, start_scheduler=False)
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 57000)),
            base_url="http://127.0.0.1:8787",
        ) as local,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("203.0.113.10", 57001)),
            base_url="http://203.0.113.10:8787",
        ) as lan,
    ):
        years = (await local.get("/api/v1/media/years")).json()
        years_all = {entry["year"]: entry["count"] for entry in years["years"]}
        assert years_all[2025] == 2
        assert years_all[2024] >= 1
        assert years_all[current_year] >= 1
        assert 2023 not in years_all
        assert [entry["year"] for entry in years["years"]] == sorted(
            years_all, reverse=True
        )
        videos_only = (await local.get("/api/v1/media/years?media_type=video")).json()
        assert videos_only["years"] == [{"year": 2025, "count": 1}]

        now = datetime.now(UTC)
        default_memories = await local.get("/api/v1/media/memories?limit=24")
        assert default_memories.status_code == 200
        default_body = default_memories.json()
        assert default_body["month"] == now.month and default_body["day"] == now.day
        assert all(
            item["uid"] != "years-current" for item in default_body["items"]
        )
        memories = (
            await local.get("/api/v1/media/memories?month=7&day=12&window_days=1&limit=24")
        ).json()
        assert memories["month"] == 7 and memories["day"] == 12
        assert [item["uid"] for item in memories["items"]] == [
            "years-2025-b",
            "years-2025-a",
            "years-2024-a",
        ]
        assert memories["years"] == [2025, 2024]
        exact_day = (
            await local.get("/api/v1/media/memories?month=7&day=12&window_days=0")
        ).json()
        assert [item["uid"] for item in exact_day["items"]] == [
            "years-2025-a",
            "years-2024-a",
        ]

        similar = (await local.get("/api/v1/media/similar-source/similar")).json()
        assert similar["source_uid"] == "similar-source"
        assert [item["uid"] for item in similar["items"]] == ["similar-neighbor"]
        assert similar["items"][0]["score"] == pytest.approx(1.0, abs=1e-4)
        low_threshold = (
            await local.get(
                "/api/v1/media/similar-source/similar?min_score=0.0&limit=12"
            )
        ).json()
        assert [item["uid"] for item in low_threshold["items"]] == [
            "similar-neighbor",
            "similar-far",
        ]
        assert low_threshold["items"][1]["score"] == pytest.approx(0.0, abs=1e-4)
        missing_vec = (await local.get("/api/v1/media/similar-missing-vector/similar")).json()
        assert missing_vec == {"source_uid": "similar-missing-vector", "items": []}
        assert (await local.get("/api/v1/media/no-such-uid/similar")).status_code == 404

        original_item = media_repo.get_by_uid("original-photo")
        assert original_item is not None
        download = await local.get(
            f"/api/v1/media/{original_item.uid}/original?download=1"
        )
        assert download.status_code == 200
        disposition = download.headers["content-disposition"]
        assert disposition.startswith("attachment; filename=")
        assert "filename*=UTF-8''" in disposition
        inline = await local.get(f"/api/v1/media/{original_item.uid}/original")
        assert inline.headers["content-disposition"].startswith("inline; filename=")

        thumb_res = await local.get("/api/v1/media/similar-source/thumbnail")
        assert thumb_res.status_code == 200
        assert thumb_res.headers["cache-control"] == "private, max-age=604800"
        crop_res = await local.get(f"/api/v1/faces/{first_det.id}/crop")
        assert crop_res.status_code == 200
        assert crop_res.headers["cache-control"] == "private, max-age=604800"

        cluster_faces = (await local.get(f"/api/v1/clusters/{cluster.id}/faces?limit=1")).json()
        assert cluster_faces["cluster_id"] == cluster.id
        assert cluster_faces["total"] == 2
        assert cluster_faces["limit"] == 1 and cluster_faces["offset"] == 0
        assert len(cluster_faces["faces"]) == 1
        face_entry = cluster_faces["faces"][0]
        assert face_entry["id"] == first_det.id
        assert face_entry["media_uid"] == "faces-media"
        assert face_entry["filename"] == "faces.jpg"
        assert face_entry["bbox"] == {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}
        assert face_entry["crop_url"] == f"/api/v1/faces/{first_det.id}/crop"
        assert face_entry["thumbnail_url"] == "/api/v1/media/faces-media/thumbnail"
        page_two = (
            await local.get(f"/api/v1/clusters/{cluster.id}/faces?limit=1&offset=1")
        ).json()
        assert [entry["id"] for entry in page_two["faces"]] == [second_det.id]
        assert (await local.get("/api/v1/clusters/999999/faces")).status_code == 404

        assigned = await local.post(
            "/api/v1/faces/assign",
            json={"detection_ids": [assign_one.id, assign_two.id], "person_name": "Alex"},
        )
        assert assigned.status_code == 200
        assigned_body = assigned.json()
        assert assigned_body["name"] == "Alex"
        assert people_repo.get_detection(assign_one.id).person_id == assigned_body["id"]
        assert people_repo.get_detection(assign_one.id).manual_lock is True
        assert people_repo.get_detection(assign_two.id).person_id == assigned_body["id"]
        assert people_repo.get_cluster(assign_cluster.id).retired is True
        assert (await local.post("/api/v1/faces/assign", json={"detection_ids": []})).status_code == 400
        assert (
            await local.post(
                "/api/v1/faces/assign", json={"detection_ids": [assign_one.id]}
            )
        ).status_code == 400
        assert (
            await local.post(
                "/api/v1/faces/assign",
                json={"detection_ids": [assign_one.id], "person_id": 999999},
            )
        ).status_code == 404

        ignored = await local.post(
            "/api/v1/faces/ignore",
            json={"detection_ids": [ignore_one.id, ignore_two.id]},
        )
        assert ignored.status_code == 200
        assert ignored.json() == {"ignored_count": 2}
        for det_id in (ignore_one.id, ignore_two.id):
            det = people_repo.get_detection(det_id)
            assert det.ignored is True
            assert det.manual_lock is True
            assert det.person_id is None
            assert det.cluster_id is None
        assert people_repo.get_cluster(ignore_cluster.id).retired is True
        assert (
            await local.post("/api/v1/faces/ignore", json={"detection_ids": []})
        ).status_code == 400

        assert (await lan.get("/api/v1/media/years")).status_code == 401
        assert (await lan.get("/api/v1/media/memories?month=7&day=12")).status_code == 401
        assert (await lan.get("/api/v1/clusters/1/faces")).status_code == 401
        assert (
            await lan.post("/api/v1/faces/ignore", json={"detection_ids": [1]})
        ).status_code == 401


@pytest.mark.asyncio
async def test_places_api_status_backfill_loopback_and_index_status_fields(
    hub_context: HubContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = hub_context
    media_repo = ctx.media_repo
    media_repo.upsert(
        uid="api-geo-1",
        media_type="photo",
        filename="g.jpg",
        captured_at="2024-06-01T00:00:00+00:00",
        latitude=12.3456,
        longitude=78.9012,
    )
    media_repo.upsert(
        uid="api-geo-null",
        media_type="photo",
        filename="n.jpg",
        captured_at="2024-06-02T00:00:00+00:00",
        latitude=0.0,
        longitude=0.0,
    )
    clip_thumb = _save_webp(ctx.settings.data_dir / "pending-face.webp", (1, 2, 3))
    clip = media_repo.upsert(
        uid="api-clip",
        media_type="video",
        filename="clip.mp4",
        captured_at="2024-06-03T00:00:00+00:00",
        thumbnail_path=str(clip_thumb),
    )
    media_repo.mark_indexed(clip.id, model_version=ctx.settings.index_model_version)

    def _fake_search(coords: list[tuple[float, float]]) -> list[dict[str, str]]:
        return [
            {"city": "Testville", "state": "Test Region", "country": "Testland"}
            for _ in coords
        ]

    monkeypatch.setattr("proton_photo_hub.ml.places.reverse_geocode.search", _fake_search)
    app = create_app(ctx, start_scheduler=False)
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 57100)),
            base_url="http://127.0.0.1:8787",
        ) as local,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("203.0.113.20", 57101)),
            base_url="http://203.0.113.20:8787",
        ) as lan,
    ):
        status = await local.get("/api/v1/places/status")
        assert status.status_code == 200
        assert status.json() == {
            "geotagged_total": 2,
            "resolved": 0,
            "pending": 2,
            "distinct_places": 0,
        }
        assert (await lan.get("/api/v1/places/status")).status_code == 401
        assert (await lan.post("/api/v1/places/backfill?limit=10")).status_code == 403
        assert (await local.post("/api/v1/places/backfill?limit=0")).status_code == 422
        backfill = await local.post("/api/v1/places/backfill?limit=10")
        assert backfill.status_code == 200
        body = backfill.json()
        assert body["processed"] == 2
        assert body["updated"] == 1
        assert body["events_refreshed"] is True
        assert body["status"] == {
            "geotagged_total": 2,
            "resolved": 2,
            "pending": 0,
            "distinct_places": 1,
        }
        resolved = media_repo.get_by_uid("api-geo-1")
        assert resolved is not None and resolved.place_label == "Testville, Testland"
        null_item = media_repo.get_by_uid("api-geo-null")
        assert null_item is not None and null_item.place_resolved is True
        assert null_item.place_city is None

        index_status = await local.get("/api/v1/index/status")
        assert index_status.status_code == 200
        payload = index_status.json()
        assert payload["detect_video_faces"] is True
        assert payload["index_batch_size"] == 8
        assert payload["counts"]["videos_pending_face_scan"] == 1
        places = (await local.get("/api/v1/search/places")).json()
        assert places == {
            "places": [
                {
                    "label": "Testville, Testland",
                    "city": "Testville",
                    "country": "Testland",
                    "count": 1,
                }
            ]
        }
        assert (await lan.get("/api/v1/search/places")).status_code == 401


def test_place_filter_endpoint_and_search_places_api(hub_context: HubContext) -> None:
    # Covered synchronously through the repository/search engine used by route handlers.
    media_repo = hub_context.media_repo
    media_repo.upsert(
        uid="route-place-1",
        media_type="photo",
        filename="one.jpg",
        captured_at="2024-06-01T00:00:00+00:00",
    )
    row = media_repo.get_by_uid("route-place-1")
    assert row is not None
    media_repo.bulk_update_places([(row.id, "Testville", "Test Region", "Testland")])
    res = hub_context.search_engine.search(
        "Testville", filters=SearchFilters(media_type="photo")
    )
    assert [hit.item.uid for hit in res.results] == ["route-place-1"]


def test_people_service_assign_and_ignore_methods_directly(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    service = PeopleService(db=db, clustering=clustering, face_crops_dir=tmp_path / "crops")
    try:
        media_id = _make_media(media_repo, "svc-media")
        cluster = people_repo.create_cluster()
        det_one = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.1, 0.1, 0.2, 0.2),
            confidence=0.99,
            embedding=_basis(512, (0, 1.0)),
            cluster_id=cluster.id,
        )
        det_two = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.3, 0.3, 0.2, 0.2),
            confidence=0.98,
            embedding=_basis(512, (0, 0.99), (6, 0.1)),
            cluster_id=cluster.id,
        )
        person = service.assign_detections([det_one.id, det_two.id], person_name="Alex")
        assert person.name == "Alex"
        assert people_repo.get_cluster(cluster.id).retired is True
        assert len(people_repo.list_prototypes_for_person(person.id)) == 1
        assert people_repo.get_detection(det_one.id).cluster_id is None
        assert people_repo.get_detection(det_two.id).cluster_id is None

        ignored_count = service.ignore_detections([det_one.id, det_two.id])
        assert ignored_count == 2
        assert people_repo.list_prototypes_for_person(person.id) == []
        assert people_repo.get_detection(det_one.id).ignored is True
        with pytest.raises(ValueError):
            service.assign_detections([], person_name="Alex")
        with pytest.raises(ValueError):
            service.ignore_detections([])

        # Cherry-picking a subset from an unnamed mixed cluster must detach those faces
        # so cluster inspection and later cluster-wide naming cannot steal them.
        mixed = people_repo.create_cluster()
        first = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.1, 0.1, 0.2, 0.2),
            confidence=0.99,
            embedding=_basis(512, (10, 1.0)),
            cluster_id=mixed.id,
        )
        second = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.2, 0.2, 0.2, 0.2),
            confidence=0.98,
            embedding=_basis(512, (7, 1.0)),
            cluster_id=mixed.id,
        )
        third = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.3, 0.3, 0.2, 0.2),
            confidence=0.97,
            embedding=_basis(512, (7, 0.99), (8, 0.1)),
            cluster_id=mixed.id,
        )
        alex = service.assign_detections([first.id], person_name="Alex1")
        assert people_repo.get_detection(first.id).cluster_id is None
        assert people_repo.get_cluster(mixed.id).retired is False
        visible = service.list_cluster_faces(mixed.id)
        assert visible["total"] == 2
        assert {face["id"] for face in visible["faces"]} == {second.id, third.id}
        unnamed = {entry["id"]: entry for entry in service.list_unnamed_clusters()}
        assert unnamed[mixed.id]["detection_count"] == 2
        assert first.id not in unnamed[mixed.id]["sample_detection_ids"]
        bob = service.name_cluster(mixed.id, "Bob")
        assert people_repo.get_detection(first.id).person_id == alex.id
        assert people_repo.get_detection(second.id).person_id == bob.id
        assert people_repo.get_detection(third.id).person_id == bob.id

        # Retroactive auto-matching also detaches faces from unnamed clusters.
        retro_cluster = people_repo.create_cluster()
        retro_det = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.4, 0.4, 0.2, 0.2),
            confidence=0.99,
            embedding=_basis(512, (10, 1.0)),
            cluster_id=retro_cluster.id,
        )
        matched = clustering.retroactive_match_unassigned(target_person_id=alex.id)
        assert matched == 1
        retro_after = people_repo.get_detection(retro_det.id)
        assert retro_after.person_id == alex.id
        assert retro_after.cluster_id is None
        assert people_repo.get_cluster(retro_cluster.id).retired is True

        # Ignoring a cluster must never override faces already assigned to a Person.
        stale_cluster = people_repo.create_cluster()
        assigned_det = people_repo.add_detection(
            media_id=media_id,
            bbox=(0.5, 0.5, 0.2, 0.2),
            confidence=0.99,
            embedding=_basis(512, (9, 1.0)),
            cluster_id=stale_cluster.id,
        )
        people_repo.assign_detections_to_person_batch(
            [assigned_det.id], alex.id, manual_lock=True, clear_cluster=True
        )
        service.ignore_cluster(stale_cluster.id, True)
        assert people_repo.get_detection(assigned_det.id).ignored is False
        assert people_repo.get_detection(assigned_det.id).person_id == alex.id
    finally:
        db.close()


def test_memories_leap_year_window_expands_both_calendar_lengths(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    try:
        for uid, captured_at in (
            ("mem-feb28", "2023-02-28T10:00:00+00:00"),
            ("mem-feb29", "2024-02-29T10:00:00+00:00"),
            ("mem-mar01", "2024-03-01T10:00:00+00:00"),
        ):
            media_repo.upsert(
                uid=uid,
                media_type="photo",
                filename=f"{uid}.jpg",
                captured_at=captured_at,
            )
        items, years = media_repo.list_memories(
            month=3, day=1, window_days=1, exclude_year=2099
        )
        assert {item.uid for item in items} == {"mem-feb28", "mem-feb29", "mem-mar01"}
        assert years == [2024, 2023]
        items_feb, _ = media_repo.list_memories(
            month=2, day=28, window_days=1, exclude_year=2099
        )
        assert {item.uid for item in items_feb} == {"mem-feb28", "mem-feb29", "mem-mar01"}
    finally:
        db.close()
