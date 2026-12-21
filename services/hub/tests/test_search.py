from datetime import date
from pathlib import Path

import numpy as np

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    GroupingRepository,
    MediaRepository,
    PeopleRepository,
    VectorRepository,
)
from proton_photo_hub.search.engine import HybridSearchEngine, SearchFilters
from proton_photo_hub.search.parser import parse_query


class _FixedQueryEmbedder:
    dim = 768

    def __init__(self, vectors: dict[str, np.ndarray]) -> None:
        self._vectors = vectors

    def embed_image(self, image_path: Path) -> np.ndarray:  # pragma: no cover - unused
        raise NotImplementedError

    def embed_query(self, text: str) -> np.ndarray:
        return self._vectors[text.strip().lower()]


def _basis(dim: int, index: int, value: float = 1.0) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    vec[index] = value
    return vec / np.linalg.norm(vec)


def test_parse_query_extracts_people_dates_and_residual_text() -> None:
    parsed = parse_query(
        "Sarah beach 2024",
        known_people=["Sarah", "Leo"],
    )
    assert parsed.person_names == ["Sarah"]
    assert parsed.date_from == "2024-01-01T00:00:00+00:00"
    assert parsed.date_to == "2024-12-31T23:59:59+00:00"
    assert parsed.semantic_text == "beach"

    multi = parse_query(
        "Uncle Bob and Leo July 2024 cake",
        known_people=["Bob", "Uncle Bob", "Leo"],
    )
    assert multi.person_names == ["Uncle Bob", "Leo"]
    assert multi.date_from == "2024-07-01T00:00:00+00:00"
    assert multi.date_to == "2024-07-31T23:59:59+00:00"
    assert multi.semantic_text == "cake"

    rel = parse_query(
        "last summer mountains",
        known_people=["Sarah"],
        reference_date=date(2025, 3, 1),
    )
    assert rel.date_from == "2024-06-01T00:00:00+00:00"
    assert rel.date_to == "2024-08-31T23:59:59+00:00"
    assert rel.semantic_text == "mountains"

    scene = parse_query("sunset over mountains", known_people=["Sarah"])
    assert scene.person_names == []
    assert scene.date_from is None
    assert scene.date_to is None
    assert scene.semantic_text == "sunset over mountains"


def test_hybrid_search_avoids_knn_starvation_supports_and_filter_and_pagination(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    vec_repo = VectorRepository(db)
    group_repo = GroupingRepository(db)

    beach_vec = _basis(768, 0)
    other_vec = _basis(768, 1)

    sarah = people_repo.create_person("Sarah", centroid=_basis(512, 0))
    leo = people_repo.create_person("Leo", centroid=_basis(512, 1))

    # 20 decoy beach photos with similarity 1.0 (no Sarah)
    for i in range(20):
        item = media_repo.upsert(
            uid=f"decoy-{i:02d}",
            media_type="photo",
            filename=f"decoy-{i:02d}.jpg",
            captured_at=f"2024-06-{i + 1:02d}T10:00:00+00:00",
        )
        vec_repo.upsert_media_embedding(item.id, beach_vec)

    # Sarah's beach photo has lower global similarity (0.2) — post-filter top-5 KNN would miss it!
    sarah_photo = media_repo.upsert(
        uid="sarah-beach",
        media_type="photo",
        filename="sarah-beach.jpg",
        captured_at="2024-07-10T12:00:00+00:00",
    )
    low_sim = np.zeros(768, dtype=np.float32)
    low_sim[0] = 0.2
    low_sim[1] = float(np.sqrt(1.0 - 0.04))
    vec_repo.upsert_media_embedding(sarah_photo.id, low_sim)
    people_repo.add_detection(
        media_id=sarah_photo.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, 0),
        person_id=sarah.id,
    )

    # Photo with both Sarah and Leo
    both_photo = media_repo.upsert(
        uid="both-photo",
        media_type="photo",
        filename="both.jpg",
        captured_at="2024-08-01T12:00:00+00:00",
    )
    vec_repo.upsert_media_embedding(both_photo.id, other_vec)
    people_repo.add_detection(
        media_id=both_photo.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, 0),
        person_id=sarah.id,
    )
    people_repo.add_detection(
        media_id=both_photo.id,
        bbox=(0.5, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, 1),
        person_id=leo.id,
    )

    # Soft-deleted Sarah photo must be excluded
    deleted_photo = media_repo.upsert(
        uid="sarah-deleted",
        media_type="photo",
        filename="deleted.jpg",
        captured_at="2024-09-01T12:00:00+00:00",
    )
    vec_repo.upsert_media_embedding(deleted_photo.id, beach_vec)
    people_repo.add_detection(
        media_id=deleted_photo.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, 0),
        person_id=sarah.id,
    )
    media_repo.soft_delete("sarah-deleted")

    engine = HybridSearchEngine(
        db=db,
        embedder=_FixedQueryEmbedder({"beach": beach_vec}),
    )

    # Must find sarah-beach despite 20 higher-scoring decoy photos
    sarah_hits = engine.search("Sarah beach 2024", limit=5)
    assert sarah_hits.parsed.person_names == ["Sarah"]
    assert [hit.item.uid for hit in sarah_hits.results] == ["sarah-beach", "both-photo"]

    # Multi-person AND intersection
    both_hits = engine.search("", filters=SearchFilters(person_ids=[sarah.id, leo.id]))
    assert [hit.item.uid for hit in both_hits.results] == ["both-photo"]

    # Filter-only pagination sorted newest first
    all_page = engine.search("", limit=5, offset=5)
    assert all_page.total == 22
    assert len(all_page.results) == 5
    assert all_page.results[0].item.captured_at >= all_page.results[1].item.captured_at

    # Collection filter
    col = group_repo.create_collection("Trip", kind="manual")
    group_repo.add_collection_item(col.id, sarah_photo.id)
    col_hits = engine.search("", filters=SearchFilters(collection_id=col.id))
    assert [hit.item.uid for hit in col_hits.results] == ["sarah-beach"]

    # Smart Collection combined with explicit person, date, media_type, and semantic query
    smart_col = group_repo.create_collection("Sarah 2024", kind="smart", smart_query="Sarah 2024")
    combined_person = engine.search(
        "",
        filters=SearchFilters(collection_id=smart_col.id, person_ids=[leo.id]),
    )
    assert [hit.item.uid for hit in combined_person.results] == ["both-photo"]

    combined_date = engine.search(
        "beach",
        filters=SearchFilters(
            collection_id=smart_col.id,
            date_from="2024-07-01T00:00:00+00:00",
            date_to="2024-07-31T23:59:59+00:00",
            media_type="photo",
        ),
    )
    assert [hit.item.uid for hit in combined_date.results] == ["sarah-beach"]

    combined_empty = engine.search(
        "",
        filters=SearchFilters(collection_id=smart_col.id, media_type="video"),
    )
    assert combined_empty.results == []
    db.close()


def test_search_short_circuits_empty_semantic_index_without_loading_embedder(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    media_repo.upsert(
        uid="pending-photo",
        media_type="photo",
        filename="pending.jpg",
        captured_at="2024-06-01T10:00:00+00:00",
    )

    class _FailIfCalledEmbedder:
        dim = 768

        def embed_image(self, image_path: Path) -> np.ndarray:
            raise AssertionError("embed_image should not be called")

        def embed_query(self, text: str) -> np.ndarray:
            raise AssertionError("embed_query should not be called on empty index")

    engine = HybridSearchEngine(db=db, embedder=_FailIfCalledEmbedder())

    pure = engine.search("baby")
    assert pure.total == 0
    assert pure.results == []

    filtered = engine.search("baby", filters=SearchFilters(media_type="photo"))
    assert filtered.total == 0
    assert filtered.results == []
    db.close()


def test_recurring_calendar_metadata_inclusive_date_to_and_person_aliases(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)

    p1 = media_repo.upsert(
        uid="jun16",
        media_type="photo",
        filename="park_01.jpg",
        captured_at="2024-06-16T10:00:00+00:00",  # Sunday (weekend), day 16
    )
    media_repo.upsert(
        uid="jul16",
        media_type="photo",
        filename="home_02.jpg",
        captured_at="2024-07-16T15:00:00+00:00",  # Tuesday, day 16
    )
    media_repo.upsert(
        uid="aug16",
        media_type="photo",
        filename="beach_03.jpg",
        captured_at="2025-08-16T18:30:00+00:00",  # Saturday (weekend), Aug 16
    )
    media_repo.upsert(
        uid="jul10-late",
        media_type="video",
        filename="clip_04.mp4",
        captured_at="2024-07-10T20:15:00+00:00",  # Wednesday
    )

    sam = people_repo.create_person("Sam", centroid=_basis(512, 0))
    people_repo.add_person_alias(sam.id, "Buddy")
    people_repo.add_detection(
        media_id=p1.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=_basis(512, 0),
        person_id=sam.id,
    )

    class _FailIfCalledEmbedder:
        dim = 768

        def embed_image(self, image_path: Path) -> np.ndarray:
            raise AssertionError("embed_image should not be called")

        def embed_query(self, text: str) -> np.ndarray:
            raise AssertionError(f"embed_query should not be called for pure filter query: {text}")

    engine = HybridSearchEngine(db=db, embedder=_FailIfCalledEmbedder())

    monthly = engine.search("on 16th of every month")
    assert monthly.parsed.day_of_month == 16
    assert monthly.parsed.semantic_text == ""
    assert {hit.item.uid for hit in monthly.results} == {"jun16", "jul16", "aug16"}

    alias_monthly = engine.search("Buddy on 16th of every month")
    assert alias_monthly.parsed.person_names == ["Buddy"]
    assert alias_monthly.parsed.day_of_month == 16
    assert alias_monthly.parsed.semantic_text == ""
    assert [hit.item.uid for hit in alias_monthly.results] == ["jun16"]

    aug_only = engine.search("every August")
    assert aug_only.parsed.month_of_year == 8
    assert aug_only.parsed.semantic_text == ""
    assert [hit.item.uid for hit in aug_only.results] == ["aug16"]

    aug_16 = engine.search("Aug 16")
    assert aug_16.parsed.month_of_year == 8
    assert aug_16.parsed.day_of_month == 16
    assert [hit.item.uid for hit in aug_16.results] == ["aug16"]

    weekends = engine.search("weekends")
    assert weekends.parsed.weekdays == [0, 6]
    assert {hit.item.uid for hit in weekends.results} == {"jun16", "aug16"}

    by_filename = engine.search("filename:park")
    assert by_filename.parsed.filename_contains == "park"
    assert [hit.item.uid for hit in by_filename.results] == ["jun16"]

    by_ext = engine.search("ext:mp4")
    assert by_ext.parsed.filename_contains == ".mp4"
    assert [hit.item.uid for hit in by_ext.results] == ["jul10-late"]

    inclusive_to = engine.search(
        "",
        filters=SearchFilters(date_from="2024-07-10", date_to="2024-07-10"),
    )
    assert [hit.item.uid for hit in inclusive_to.results] == ["jul10-late"]
    db.close()


def test_proton_tags_camera_and_ocr_fts_vector_fusion(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)

    doc_item = media_repo.upsert(
        uid="doc-invoice",
        media_type="photo",
        filename="scan_01.png",
        camera_model="Pixel 9 Pro",
        proton_tags=["screenshots"],
        captured_at="2024-09-01T10:00:00+00:00",
    )
    media_repo.set_ocr_result(
        doc_item.id,
        ocr_text="Annual Invoice 2024 Receipt Total 42.00",
        status="done",
    )
    fav_item = media_repo.upsert(
        uid="fav-sunset",
        media_type="photo",
        filename="sunset.jpg",
        camera_model="iPhone 15",
        proton_tags=["favorites"],
        captured_at="2024-09-02T10:00:00+00:00",
    )
    vec_repo.upsert_media_embedding(fav_item.id, _basis(768, 0))
    vec_repo.upsert_ocr_embedding(doc_item.id, _basis(768, 1))

    engine = HybridSearchEngine(
        db=db,
        embedder=_FixedQueryEmbedder({"receipt": _basis(768, 1), "invoice": _basis(768, 1)}),
    )

    shots = engine.search("screenshots")
    assert shots.parsed.tags == ["screenshots"]
    assert [hit.item.uid for hit in shots.results] == ["doc-invoice"]

    favs = engine.search("tag:favorites")
    assert [hit.item.uid for hit in favs.results] == ["fav-sunset"]

    cam = engine.search("camera:Pixel")
    assert [hit.item.uid for hit in cam.results] == ["doc-invoice"]

    docs = engine.search("documents")
    assert docs.parsed.has_text is True
    assert [hit.item.uid for hit in docs.results] == ["doc-invoice"]

    exact_ocr = engine.search('ocr:"Receipt Total"')
    assert [hit.item.uid for hit in exact_ocr.results] == ["doc-invoice"]

    # Normal semantic query stays pure visual (does not pull in OCR-only matches).
    plain_semantic = engine.search("invoice")
    assert [hit.item.uid for hit in plain_semantic.results] == ["fav-sunset"]

    # Explicit document / OCR searches still fuse OCR FTS5 + OCR vector matches.
    explicit_docs = engine.search("documents invoice")
    assert explicit_docs.results[0].item.uid == "doc-invoice"
    assert (explicit_docs.results[0].score or 0.0) > 1.0

    explicit_filter = engine.search("invoice", filters=SearchFilters(has_text=True))
    assert explicit_filter.results[0].item.uid == "doc-invoice"
    assert (explicit_filter.results[0].score or 0.0) > 1.0
    db.close()
