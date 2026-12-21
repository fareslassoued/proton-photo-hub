from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import numpy as np

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    MediaRepository,
    PeopleRepository,
    SyncAndCacheRepository,
    VectorRepository,
)
from proton_photo_hub.sources.base import SourceMediaItem, ThumbnailData, TimelinePage
from proton_photo_hub.sync.cache import OriginalCacheService
from proton_photo_hub.sync.engine import SyncEngine


class _ReconcilingSource:
    source_key = "fake"

    def __init__(self, pages: list[TimelinePage], *, fail_second: bool = False) -> None:
        self.pages = pages
        self.fail_second = fail_second
        self.calls = 0

    def get_auth_status(self) -> dict[str, object]:
        return {"authenticated": True}

    def start_login(self) -> dict[str, object]:
        return {"status": "authenticated"}

    def sync_timeline(self, cursor: str | None, limit: int) -> TimelinePage:
        self.calls += 1
        idx = int(cursor) if cursor is not None else 0
        if self.fail_second and idx >= 1:
            raise RuntimeError("interrupted mid-sync")
        return self.pages[idx]

    def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
        return ThumbnailData(bytes=b"thumb", content_type="image/webp", variant="type2")

    def open_original(self, uid: str) -> BinaryIO:
        return BytesIO(b"original-bytes")


def test_complete_sync_soft_deletes_missing_items_and_preserves_people(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    vec_repo = VectorRepository(db)
    sync_repo = SyncAndCacheRepository(db)

    src_initial = _ReconcilingSource(
        [
            TimelinePage(
                items=[
                    SourceMediaItem("keep-1", "photo", "keep.jpg", "image/jpeg", 10, 10, 10, "2024-06-01T00:00:00+00:00"),
                    SourceMediaItem("gone-1", "photo", "gone.jpg", "image/jpeg", 10, 10, 10, "2024-06-02T00:00:00+00:00"),
                ],
                next_cursor=None,
                has_more=False,
                all_known_uids=["keep-1", "gone-1"],
            )
        ]
    )
    engine = SyncEngine(db=db, source=src_initial, thumbnails_dir=tmp_path / "thumbnails")
    engine.run_sync()

    gone = media_repo.get_by_uid("gone-1")
    assert gone is not None
    thumb_path = Path(gone.thumbnail_path or "")
    assert thumb_path.exists()

    vec = np.zeros(768, dtype=np.float32)
    vec[0] = 1.0
    vec_repo.upsert_media_embedding(gone.id, vec)

    cache = OriginalCacheService(
        db=db, source=src_initial, cache_dir=tmp_path / "cache" / "originals", max_bytes=10_000
    )
    with cache.open_original("gone-1") as s:
        assert s.read() == b"original-bytes"
    orig_entry = sync_repo.get_cache_entry(gone.id)
    assert orig_entry is not None
    assert Path(orig_entry.file_path).exists()

    centroid = np.zeros(512, dtype=np.float32)
    centroid[2] = 1.0
    person = people_repo.create_person("Sarah", centroid=centroid)
    people_repo.add_detection(
        media_id=gone.id,
        bbox=(0.1, 0.1, 0.2, 0.2),
        confidence=0.99,
        embedding=centroid,
        person_id=person.id,
    )

    # Partial/failed sync must NOT soft-delete gone-1
    src_partial = _ReconcilingSource(
        [
            TimelinePage(
                items=[
                    SourceMediaItem("keep-1", "photo", "keep.jpg", "image/jpeg", 10, 10, 10, "2024-06-01T00:00:00+00:00")
                ],
                next_cursor="1",
                has_more=True,
            ),
            TimelinePage(items=[], next_cursor=None, has_more=False, all_known_uids=["keep-1"]),
        ],
        fail_second=True,
    )
    try:
        SyncEngine(db=db, source=src_partial, thumbnails_dir=tmp_path / "thumbnails").run_sync(
            force_full=True
        )
    except RuntimeError:
        pass
    assert media_repo.get_by_uid("gone-1").deleted_at is None
    assert sync_repo.get_sync_state("fake").cursor == "1"
    assert sync_repo.get_sync_state("fake").last_full_sync_at is not None

    # Complete sync resumes from cursor "1" omitting gone-1 and reconciles deletion cleanly
    src_after = _ReconcilingSource(
        [
            TimelinePage(
                items=[
                    SourceMediaItem("keep-1", "photo", "keep.jpg", "image/jpeg", 10, 10, 10, "2024-06-01T00:00:00+00:00")
                ],
                next_cursor="1",
                has_more=True,
            ),
            TimelinePage(
                items=[],
                next_cursor=None,
                has_more=False,
                all_known_uids=["keep-1"],
            ),
        ]
    )
    result = SyncEngine(db=db, source=src_after, thumbnails_dir=tmp_path / "thumbnails").run_sync()
    assert result.mode == "full"
    assert result.deleted_count == 1
    assert [m.uid for m in media_repo.list_active()] == ["keep-1"]
    assert media_repo.get_by_uid("gone-1").deleted_at is not None
    assert not thumb_path.exists()
    assert not Path(orig_entry.file_path).exists()
    assert sync_repo.get_cache_entry(gone.id) is None
    assert gone.id not in vec_repo.get_media_embeddings([gone.id])

    kept_person = people_repo.get_person(person.id)
    assert kept_person is not None
    assert kept_person.name == "Sarah"
    assert kept_person.media_count == 0
    assert kept_person.centroid is not None
    db.close()


def test_soft_delete_recomputes_centroid_and_scheduler_runs_pipeline(tmp_path: Path) -> None:
    import time

    from proton_photo_hub.api.app import create_app
    from proton_photo_hub.api.context import HubContext
    from proton_photo_hub.config import HubSettings
    from proton_photo_hub.ml.clustering import FaceClusteringService
    from proton_photo_hub.sync.engine import SyncScheduler

    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    people_repo = PeopleRepository(db)
    clustering = FaceClusteringService(db=db)

    class _JpegThumbSource(_ReconcilingSource):
        def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
            return ThumbnailData(bytes=b"\xff\xd8\xff\xe0jpg", content_type="image/jpeg", variant="type2")

    src1 = _JpegThumbSource(
        [
            TimelinePage(
                items=[
                    SourceMediaItem("p1", "photo", "p1.jpg", "image/jpeg", 10, 10, 10, "2024-06-01T00:00:00+00:00"),
                    SourceMediaItem("p2", "photo", "p2.jpg", "image/jpeg", 10, 10, 10, "2024-06-02T00:00:00+00:00"),
                ],
                next_cursor=None,
                has_more=False,
                all_known_uids=["p1", "p2"],
            )
        ]
    )
    engine = SyncEngine(
        db=db,
        source=src1,
        thumbnails_dir=tmp_path / "thumbnails",
        on_media_soft_deleted=lambda pids: [clustering.recompute_person_centroid(pid) for pid in pids],
    )
    engine.run_sync()

    m1 = media_repo.get_by_uid("p1")
    m2 = media_repo.get_by_uid("p2")
    assert m1 is not None and m2 is not None
    # Source MIME type preserved in thumbnail file extension
    assert (m1.thumbnail_path or "").endswith(".jpg")

    v1 = np.zeros(512, dtype=np.float32)
    v1[0] = 1.0
    v2 = np.zeros(512, dtype=np.float32)
    v2[1] = 1.0
    person = people_repo.create_person("Leo", centroid=v1)
    d1 = people_repo.add_detection(
        media_id=m1.id, bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99, embedding=v1, person_id=person.id
    )
    d2 = people_repo.add_detection(
        media_id=m2.id, bbox=(0.1, 0.1, 0.2, 0.2), confidence=0.99, embedding=v2, person_id=person.id
    )
    people_repo.update_person_centroid(person.id, v1, representative_detection_id=d1.id)

    # Deleting p1 must recompute Leo's centroid to v2 and swap representative_detection_id to d2!
    src2 = _JpegThumbSource(
        [
            TimelinePage(
                items=[
                    SourceMediaItem("p2", "photo", "p2.jpg", "image/jpeg", 10, 10, 10, "2024-06-02T00:00:00+00:00"),
                ],
                next_cursor=None,
                has_more=False,
                all_known_uids=["p2"],
            )
        ]
    )
    SyncEngine(
        db=db,
        source=src2,
        thumbnails_dir=tmp_path / "thumbnails",
        on_media_soft_deleted=lambda pids: [clustering.recompute_person_centroid(pid) for pid in pids],
    ).run_sync()
    updated_leo = people_repo.get_person(person.id)
    assert updated_leo is not None and updated_leo.centroid is not None
    assert updated_leo.representative_detection_id == d2.id
    assert float(np.dot(updated_leo.centroid, v2)) > 0.99

    # Verify HubContext scheduler invokes full pipeline (not just raw run_sync)
    ticks: list[int] = []
    sched = SyncScheduler(engine=engine, interval_seconds=0.05, run_fn=lambda: ticks.append(1))
    sched.start()
    time.sleep(0.16)
    sched.stop()
    assert len(ticks) >= 1

    # Verify HubContext.scheduler uses run_sync_pipeline
    photos = tmp_path / "photos"
    photos.mkdir()
    ctx = HubContext.from_settings(
        HubSettings(
            _env_file=None,
            data_dir=tmp_path / "data",
            source_mode="local_folder",
            local_folder_path=photos,
            ml_backend="stub",
        )
    )
    assert ctx.scheduler._run_fn == ctx.run_sync_pipeline
    _ = create_app(ctx, start_scheduler=False)
    ctx.close()
    db.close()
