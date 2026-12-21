from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    GroupingRepository,
    MediaRepository,
    PairingRepository,
    PeopleRepository,
    SyncAndCacheRepository,
    VectorRepository,
)


def _unit_vec(dim: int, index: int) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    vec[index] = 1.0
    return vec


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "hub.sqlite", semantic_dim=768, face_dim=512)
    database.migrate()
    yield database
    database.close()


def test_media_repository_upsert_order_and_soft_delete(db: Database) -> None:
    repo = MediaRepository(db)

    first = repo.upsert(
        uid="uid-1",
        media_type="photo",
        filename="a.jpg",
        mime_type="image/jpeg",
        size_bytes=100,
        width=800,
        height=600,
        captured_at="2024-06-01T10:00:00+00:00",
        thumbnail_path="thumbnails/uid-1.webp",
        thumbnail_variant="type2",
    )
    second = repo.upsert(
        uid="uid-2",
        media_type="video",
        filename="b.mp4",
        mime_type="video/mp4",
        size_bytes=500,
        width=1920,
        height=1080,
        captured_at="2024-06-02T10:00:00+00:00",
        thumbnail_path="thumbnails/uid-2.webp",
        thumbnail_variant="type1",
    )
    updated_first = repo.upsert(
        uid="uid-1",
        media_type="photo",
        filename="a-renamed.jpg",
        mime_type="image/jpeg",
        size_bytes=120,
        width=800,
        height=600,
        captured_at="2024-06-01T10:00:00+00:00",
        thumbnail_path="thumbnails/uid-1.webp",
        thumbnail_variant="type2",
    )
    assert updated_first.id == first.id
    assert repo.get_by_uid("uid-1").filename == "a-renamed.jpg"

    active = repo.list_active()
    assert [item.uid for item in active] == ["uid-2", "uid-1"]

    pending = repo.list_pending_index(model_version="v1", media_type="photo")
    assert [item.uid for item in pending] == ["uid-1"]

    repo.mark_indexed(first.id, model_version="v1")
    assert repo.list_pending_index(model_version="v1", media_type="photo") == []

    repo.mark_failed(second.id, error="corrupt thumbnail")
    assert repo.get_by_uid("uid-2").indexed_status == "failed"
    assert repo.get_by_uid("uid-2").indexed_error == "corrupt thumbnail"

    repo.soft_delete("uid-1")
    assert [item.uid for item in repo.list_active()] == ["uid-2"]
    assert repo.get_by_uid("uid-1").deleted_at is not None


def test_vector_repository_semantic_knn_and_face_embeddings(db: Database) -> None:
    media_repo = MediaRepository(db)
    vec_repo = VectorRepository(db)

    m1 = media_repo.upsert(
        uid="m1",
        media_type="photo",
        filename="beach.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        width=100,
        height=100,
        captured_at="2024-01-01T00:00:00+00:00",
    )
    m2 = media_repo.upsert(
        uid="m2",
        media_type="photo",
        filename="mountain.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        width=100,
        height=100,
        captured_at="2024-01-02T00:00:00+00:00",
    )
    m3 = media_repo.upsert(
        uid="m3",
        media_type="photo",
        filename="deleted-beach.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        width=100,
        height=100,
        captured_at="2024-01-03T00:00:00+00:00",
    )

    vec_repo.upsert_media_embedding(m1.id, _unit_vec(768, 0))
    vec_repo.upsert_media_embedding(m2.id, _unit_vec(768, 1))
    vec_repo.upsert_media_embedding(m3.id, _unit_vec(768, 0))
    media_repo.soft_delete("m3")

    hits = vec_repo.search_media_semantic(_unit_vec(768, 0), limit=5)
    assert [hit.media_uid for hit in hits] == ["m1", "m2"]
    assert hits[0].score == pytest.approx(1.0, abs=1e-4)
    assert hits[1].score == pytest.approx(0.0, abs=1e-4)

    fetched = vec_repo.get_media_embeddings([m1.id, m2.id])
    assert set(fetched.keys()) == {m1.id, m2.id}
    assert fetched[m1.id].shape == (768,)


def test_people_repository_largest_first_clusters_and_flags(db: Database) -> None:
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    vec_repo = VectorRepository(db)

    m1 = media_repo.upsert(
        uid="p1",
        media_type="photo",
        filename="group.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        width=200,
        height=200,
        captured_at="2024-05-01T00:00:00+00:00",
    )
    small_cluster = people_repo.create_cluster()
    large_cluster = people_repo.create_cluster()
    ignored_cluster = people_repo.create_cluster()
    people_repo.set_cluster_ignored(ignored_cluster.id, True)

    d_small = people_repo.add_detection(
        media_id=m1.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.95,
        embedding=_unit_vec(512, 0),
        cluster_id=small_cluster.id,
    )
    vec_repo.upsert_face_embedding(d_small.id, _unit_vec(512, 0))

    for i in range(3):
        det = people_repo.add_detection(
            media_id=m1.id,
            bbox=(0.2 + i * 0.1, 0.1, 0.1, 0.1),
            confidence=0.95,
            embedding=_unit_vec(512, 1),
            cluster_id=large_cluster.id,
        )
        vec_repo.upsert_face_embedding(det.id, _unit_vec(512, 1))

    unnamed = people_repo.list_unnamed_clusters()
    assert [c.id for c in unnamed] == [large_cluster.id, small_cluster.id]
    assert [c.detection_count for c in unnamed] == [3, 1]

    person = people_repo.create_person("Sarah", centroid=_unit_vec(512, 1))
    people_repo.assign_detection_to_person(d_small.id, person.id, manual_lock=True)
    locked = people_repo.get_detection(d_small.id)
    assert locked.person_id == person.id
    assert locked.manual_lock is True
    assert people_repo.get_person_by_name("sarah").id == person.id


def test_grouping_sync_cache_and_pairing_repositories(db: Database) -> None:
    media_repo = MediaRepository(db)
    group_repo = GroupingRepository(db)
    sync_repo = SyncAndCacheRepository(db)
    pair_repo = PairingRepository(db)

    m1 = media_repo.upsert(
        uid="g1",
        media_type="photo",
        filename="g1.jpg",
        mime_type="image/jpeg",
        size_bytes=50,
        width=100,
        height=100,
        captured_at="2024-07-01T10:00:00+00:00",
    )
    manual = group_repo.create_collection("Favorites", kind="manual")
    smart = group_repo.create_collection("Leo Park", kind="smart", smart_query="Leo park")
    group_repo.add_collection_item(manual.id, m1.id)
    assert group_repo.list_collection_media_ids(manual.id) == [m1.id]
    assert smart.smart_query == "Leo park"

    group_repo.upsert_event(
        event_key="evt-1",
        title="July 1, 2024",
        start_at="2024-07-01T10:00:00+00:00",
        end_at="2024-07-01T12:00:00+00:00",
        item_count=3,
        cover_media_id=m1.id,
        media_ids=[m1.id],
    )
    evt = group_repo.get_event_by_key("evt-1")
    group_repo.set_event_custom_title(evt.id, "Lake Weekend")
    group_repo.upsert_event(
        event_key="evt-1",
        title="July 1, 2024 (refreshed)",
        start_at="2024-07-01T10:00:00+00:00",
        end_at="2024-07-01T13:00:00+00:00",
        item_count=4,
        cover_media_id=m1.id,
        media_ids=[m1.id],
    )
    refreshed = group_repo.get_event_by_key("evt-1")
    assert refreshed.custom_title == "Lake Weekend"
    assert refreshed.item_count == 4

    sync_repo.save_cursor("proton", "cursor-42")
    assert sync_repo.get_sync_state("proton").cursor == "cursor-42"

    sync_repo.upsert_cache_entry(m1.id, "/tmp/g1.jpg", size_bytes=1024)
    assert sync_repo.total_cache_bytes() == 1024
    oldest = sync_repo.list_cache_entries_lru()
    assert oldest[0].media_id == m1.id
    sync_repo.delete_cache_entry(m1.id)
    assert sync_repo.total_cache_bytes() == 0

    now = datetime.now(UTC)
    pair_repo.create_pin("hash-pin-1", expires_at=(now + timedelta(minutes=5)).isoformat())
    assert pair_repo.consume_pin("hash-pin-1", now_iso=now.isoformat()) is True
    assert pair_repo.consume_pin("hash-pin-1", now_iso=now.isoformat()) is False

    pair_repo.create_pin("hash-pin-exp", expires_at=(now - timedelta(seconds=1)).isoformat())
    assert pair_repo.consume_pin("hash-pin-exp", now_iso=now.isoformat()) is False

    device = pair_repo.create_device("Living Room TV", "hash-tok-1")
    assert pair_repo.get_active_device_by_token_hash("hash-tok-1").id == device.id
    pair_repo.revoke_device(device.id)
    assert pair_repo.get_active_device_by_token_hash("hash-tok-1") is None
