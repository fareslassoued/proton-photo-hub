from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import MediaRepository, PeopleRepository, VectorRepository
from proton_photo_hub.grouping.collections import CollectionService
from proton_photo_hub.grouping.events import EventService
from proton_photo_hub.grouping.people import PeopleService
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.search.engine import HybridSearchEngine


class _ParkEmbedder:
    dim = 768

    def embed_image(self, image_path: Path) -> np.ndarray:  # pragma: no cover - unused
        raise NotImplementedError

    def embed_query(self, text: str) -> np.ndarray:
        vec = np.zeros(768, dtype=np.float32)
        vec[0] = 1.0
        return vec


def _basis(dim: int, *weights: tuple[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for idx, val in weights:
        vec[idx] = val
    return vec / np.linalg.norm(vec)


def test_people_service_onboarding_crops_overrides_and_direct_tagging(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    crops_dir = tmp_path / "crops"
    thumbs_dir = tmp_path / "thumbs"
    thumbs_dir.mkdir()
    thumb = thumbs_dir / "t.webp"
    Image.new("RGB", (120, 120), color=(90, 120, 160)).save(thumb, format="WEBP")

    def _media(uid: str) -> int:
        return media_repo.upsert(
            uid=uid, media_type="photo", filename=f"{uid}.jpg",
            captured_at="2024-06-01T00:00:00+00:00",
            thumbnail_path=str(thumb), thumbnail_variant="type2",
        ).id

    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    svc = PeopleService(db=db, clustering=clustering, face_crops_dir=crops_dir)

    # Create 3 unnamed clusters of sizes 2, 5, 3
    small_c = people_repo.create_cluster()
    large_c = people_repo.create_cluster()
    mid_c = people_repo.create_cluster()
    for _ in range(2):
        people_repo.add_detection(
            media_id=_media(f"s-{_}"), bbox=(0.1, 0.1, 0.3, 0.3), confidence=0.95,
            embedding=_basis(512, (0, 1.0)), cluster_id=small_c.id,
        )
    large_dets = []
    for i in range(5):
        d = people_repo.add_detection(
            media_id=_media(f"l-{i}"), bbox=(0.1, 0.1, 0.3, 0.3), confidence=0.95,
            embedding=_basis(512, (1, 1.0)), cluster_id=large_c.id,
        )
        large_dets.append(d)
    for i in range(3):
        people_repo.add_detection(
            media_id=_media(f"m-{i}"), bbox=(0.1, 0.1, 0.3, 0.3), confidence=0.95,
            embedding=_basis(512, (1, 0.99), (2, 0.05)), cluster_id=mid_c.id,
        )

    # Unclustered noise matching large_c ("Leo") and two unclustered faces for "Uncle Bob"
    leo_noise = people_repo.add_detection(
        media_id=_media("leo-noise"), bbox=(0.1, 0.1, 0.3, 0.3), confidence=0.95,
        embedding=_basis(512, (1, 0.98), (3, 0.1)),
    )
    bob_1 = people_repo.add_detection(
        media_id=_media("bob-1"), bbox=(0.2, 0.2, 0.3, 0.3), confidence=0.95,
        embedding=_basis(512, (9, 1.0)),
    )
    bob_2 = people_repo.add_detection(
        media_id=_media("bob-2"), bbox=(0.2, 0.2, 0.3, 0.3), confidence=0.95,
        embedding=_basis(512, (9, 0.98), (10, 0.1)),
    )

    # Largest-first ordering + sample crops
    unnamed = svc.list_unnamed_clusters()
    assert [c["detection_count"] for c in unnamed] == [5, 3, 2]
    assert unnamed[0]["sample_detection_ids"]
    crop_file = svc.get_or_create_crop(large_dets[0].id)
    assert crop_file is not None and crop_file.exists()

    # Name large cluster "Leo" -> retroactively pulls in leo_noise
    leo = svc.name_cluster(large_c.id, "Leo")
    assert leo.name == "Leo"
    assert people_repo.get_detection(leo_noise.id).person_id == leo.id

    # Merge mid_c into Leo -> combined detections
    merged_leo = svc.merge_cluster_into_person(mid_c.id, leo.id)
    assert merged_leo.media_count == 9

    # Split one misgrouped detection into a new locked cluster
    split_cluster = svc.split_detections([large_dets[0].id])
    assert people_repo.get_detection(large_dets[0].id).cluster_id == split_cluster.id
    assert people_repo.get_detection(large_dets[0].id).person_id is None
    assert people_repo.get_detection(large_dets[0].id).manual_lock is True

    # Ignore small cluster -> hidden from default unnamed listing
    svc.ignore_cluster(small_c.id)
    assert small_c.id not in [c["id"] for c in svc.list_unnamed_clusters()]

    # Direct tagging of unclustered face creates "Uncle Bob" and pulls in matching bob_2
    bob = svc.tag_detection(bob_1.id, person_name="Uncle Bob")
    assert bob.name == "Uncle Bob"
    assert people_repo.get_detection(bob_1.id).manual_lock is True
    assert people_repo.get_detection(bob_2.id).person_id == bob.id

    # Re-clustering preserves manual overrides and ignores
    clustering.cluster_unassigned()
    assert people_repo.get_detection(bob_1.id).person_id == bob.id
    assert people_repo.get_detection(large_dets[0].id).cluster_id == split_cluster.id
    assert people_repo.get_detection(large_dets[0].id).person_id is None
    db.close()


def test_collections_smart_dynamic_and_events_preserve_custom_title(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    vec_repo = VectorRepository(db)

    search = HybridSearchEngine(db=db, embedder=_ParkEmbedder())
    collections = CollectionService(db=db, search_engine=search)
    events = EventService(db=db, gap_hours=12.0, min_items=3)

    leo = people_repo.create_person("Leo", centroid=_basis(512, (0, 1.0)))
    p1 = media_repo.upsert(
        uid="p1", media_type="photo", filename="p1.jpg", captured_at="2024-06-07T09:00:00+00:00"
    )
    p2 = media_repo.upsert(
        uid="p2", media_type="photo", filename="p2.jpg", captured_at="2024-06-07T10:00:00+00:00"
    )
    p3 = media_repo.upsert(
        uid="p3", media_type="photo", filename="p3.jpg", captured_at="2024-06-07T11:00:00+00:00"
    )
    p4 = media_repo.upsert(
        uid="p4", media_type="photo", filename="p4.jpg", captured_at="2024-06-07T12:00:00+00:00"
    )
    # 18 hours later -> distinct Event
    s1 = media_repo.upsert(
        uid="s1", media_type="photo", filename="s1.jpg", captured_at="2024-06-08T06:00:00+00:00"
    )
    s2 = media_repo.upsert(
        uid="s2", media_type="photo", filename="s2.jpg", captured_at="2024-06-08T07:00:00+00:00"
    )
    s3 = media_repo.upsert(
        uid="s3", media_type="photo", filename="s3.jpg", captured_at="2024-06-08T08:00:00+00:00"
    )
    # Isolated pair 2 days later -> below min_items=3, skipped
    media_repo.upsert(
        uid="iso1", media_type="photo", filename="i1.jpg", captured_at="2024-06-11T10:00:00+00:00"
    )
    media_repo.upsert(
        uid="iso2", media_type="photo", filename="i2.jpg", captured_at="2024-06-11T11:00:00+00:00"
    )

    for item in (p1, p2, p3, p4, s1, s2, s3):
        vec_repo.upsert_media_embedding(item.id, _basis(768, (0, 1.0)))

    # Manual collection
    manual = collections.create_collection("Favs", kind="manual")
    collections.add_item(manual.id, p1.id)
    assert [m.uid for m in collections.get_collection_items(manual.id)] == ["p1"]

    # Smart collection updates dynamically after naming/tagging Leo
    smart = collections.create_collection("Leo Park", kind="smart", smart_query="Leo park")
    assert collections.get_collection_items(smart.id) == []
    people_repo.add_detection(
        media_id=p1.id, bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99,
        embedding=_basis(512, (0, 1.0)), person_id=leo.id,
    )
    assert [m.uid for m in collections.get_collection_items(smart.id)] == ["p1"]

    # Events grouping + custom title survival across refresh with new photo
    created = events.refresh_events()
    assert len(created) == 2
    sat_event = min(created, key=lambda e: e.item_count)
    events.rename_event(sat_event.id, "Lake Weekend")

    s4 = media_repo.upsert(
        uid="s4", media_type="photo", filename="s4.jpg", captured_at="2024-06-08T09:00:00+00:00"
    )
    vec_repo.upsert_media_embedding(s4.id, _basis(768, (0, 1.0)))
    refreshed = events.refresh_events()
    assert len(refreshed) == 2
    lake = next(e for e in refreshed if e.custom_title == "Lake Weekend")
    assert lake.item_count == 4

    # Prepending an EARLIER photo into the renamed Event MUST preserve "Lake Weekend"
    s0 = media_repo.upsert(
        uid="s0", media_type="photo", filename="s0.jpg", captured_at="2024-06-08T05:00:00+00:00"
    )
    vec_repo.upsert_media_embedding(s0.id, _basis(768, (0, 1.0)))
    refreshed_earlier = events.refresh_events()
    assert len(refreshed_earlier) == 2
    lake_after_prepend = next(e for e in refreshed_earlier if e.custom_title == "Lake Weekend")
    assert lake_after_prepend.item_count == 5
    db.close()


def test_events_service_paginates_filters_years_and_includes_cover_uids(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    events = EventService(db=db, gap_hours=12.0, min_items=3)

    for uid, ts in [
        ("a1", "2025-05-01T09:00:00+00:00"),
        ("a2", "2025-05-01T10:00:00+00:00"),
        ("a3", "2025-05-01T11:00:00+00:00"),
        ("b1", "2024-06-08T09:00:00+00:00"),
        ("b2", "2024-06-08T10:00:00+00:00"),
        ("b3", "2024-06-08T11:00:00+00:00"),
        ("c1", "2023-01-02T09:00:00+00:00"),
        ("c2", "2023-01-02T10:00:00+00:00"),
        ("c3", "2023-01-02T11:00:00+00:00"),
    ]:
        media_repo.upsert(
            uid=uid,
            media_type="photo",
            filename=f"{uid}.jpg",
            captured_at=ts,
        )

    created = events.refresh_events()
    assert len(created) == 3
    lake = next(e for e in created if e.start_at.startswith("2024"))
    events.rename_event(lake.id, "Lake Weekend")

    page, total, years = events.list_events_page(limit=2, offset=0)
    assert total == 3
    assert years == [2025, 2024, 2023]
    assert [e.start_at[:4] for e in page] == ["2025", "2024"]
    assert page[0].cover_uid == "a1"
    assert page[1].cover_uid == "b1"

    page2, total2, _ = events.list_events_page(limit=2, offset=2)
    assert total2 == 3
    assert [e.start_at[:4] for e in page2] == ["2023"]

    filtered_year, year_total, _ = events.list_events_page(year=2024)
    assert year_total == 1
    assert filtered_year[0].custom_title == "Lake Weekend"

    filtered_query, query_total, _ = events.list_events_page(query="lake")
    assert query_total == 1
    assert filtered_query[0].custom_title == "Lake Weekend"

    # Cover item soft-deleted -> cover_uid is None through LEFT JOIN guard.
    media_repo.soft_delete("a1")
    year_2025, total_2025, _ = events.list_events_page(year=2025)
    assert total_2025 == 1
    assert year_2025[0].cover_uid is None
    db.close()


def test_merge_people_and_retroactive_match_leave_no_phantom_unnamed_clusters(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    clustering = FaceClusteringService(db=db, threshold=0.62, margin=0.05, min_cluster_size=3)
    svc = PeopleService(db=db, clustering=clustering, face_crops_dir=tmp_path / "crops")

    def _media(uid: str) -> int:
        return media_repo.upsert(
            uid=uid, media_type="photo", filename=f"{uid}.jpg", captured_at="2024-06-01T00:00:00+00:00"
        ).id

    # Naming cluster A creates Person A; merging A into Person B must retire A's cluster
    # so ON DELETE SET NULL cannot resurrect it as a phantom unnamed cluster.
    c_a = people_repo.create_cluster()
    for i in range(3):
        people_repo.add_detection(
            media_id=_media(f"a-{i}"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.95,
            embedding=_basis(512, (0, 1.0)), cluster_id=c_a.id,
        )
    person_a = svc.name_cluster(c_a.id, "Leo A")
    person_b = people_repo.create_person("Leo B", centroid=_basis(512, (0, 1.0)))
    svc.merge_people(person_a.id, person_b.id)
    assert people_repo.list_unnamed_clusters() == []
    assert people_repo.get_cluster(c_a.id).retired is True

    # Emptying an unnamed cluster via retroactive_match_unassigned retires it cleanly
    c_empty = people_repo.create_cluster()
    for i in range(3):
        people_repo.add_detection(
            media_id=_media(f"e-{i}"), bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.95,
            embedding=_basis(512, (0, 0.99), (1, 0.05)), cluster_id=c_empty.id,
        )
    pulled = clustering.retroactive_match_unassigned(target_person_id=person_b.id)
    assert pulled == 3
    assert people_repo.list_unnamed_clusters() == []
    assert people_repo.get_cluster(c_empty.id).retired is True

    # Vectorized matcher must skip faces inside the ambiguity margin between two Persons
    person_c = people_repo.create_person("Leo C", centroid=_basis(512, (1, 1.0)))
    ambiguous = people_repo.add_detection(
        media_id=_media("ambig-1"),
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.95,
        embedding=_basis(512, (0, 0.707), (1, 0.707)),
    )
    clear_c = people_repo.add_detection(
        media_id=_media("clear-c"),
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.95,
        embedding=_basis(512, (1, 0.99), (2, 0.05)),
    )
    matched_count = clustering.retroactive_match_unassigned()
    assert matched_count == 1
    assert people_repo.get_detection(ambiguous.id).person_id is None
    assert people_repo.get_detection(clear_c.id).person_id == person_c.id

    # Missing cluster ID raises ValueError rather than silently succeeding
    with pytest.raises(ValueError, match="Cluster not found"):
        svc.merge_cluster_into_person(999999, person_b.id)

    # Multi-person retroactive matching batches assignments across multiple people
    clear_b2 = people_repo.add_detection(
        media_id=_media("clear-b2"),
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.95,
        embedding=_basis(512, (0, 0.99), (3, 0.05)),
    )
    clear_c2 = people_repo.add_detection(
        media_id=_media("clear-c2"),
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.95,
        embedding=_basis(512, (1, 0.99), (3, 0.05)),
    )
    assert clustering.retroactive_match_unassigned() == 2
    assert people_repo.get_detection(clear_b2.id).person_id == person_b.id
    assert people_repo.get_detection(clear_c2.id).person_id == person_c.id
    db.close()


def test_list_events_page_escapes_like_wildcards(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    events = EventService(db=db, gap_hours=12.0, min_items=3)

    for idx, ts in enumerate(
        [
            "2024-06-01T09:00:00+00:00",
            "2024-06-01T10:00:00+00:00",
            "2024-06-01T11:00:00+00:00",
            "2024-06-05T09:00:00+00:00",
            "2024-06-05T10:00:00+00:00",
            "2024-06-05T11:00:00+00:00",
        ]
    ):
        media_repo.upsert(uid=f"w-{idx}", media_type="photo", filename=f"w-{idx}.jpg", captured_at=ts)

    created = events.refresh_events()
    assert len(created) == 2
    events.rename_event(created[0].id, "100% Fun")
    events.rename_event(created[1].id, "Plain Weekend")

    matched, total, _years = events.list_events_page(query="100%")
    assert total == 1
    assert [e.custom_title for e in matched] == ["100% Fun"]

    only_wildcard, total_wild, _ = events.list_events_page(query="%")
    assert total_wild == 1
    assert [e.custom_title for e in only_wildcard] == ["100% Fun"]
    db.close()
