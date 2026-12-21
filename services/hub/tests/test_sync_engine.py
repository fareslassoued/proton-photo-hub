from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import pytest

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import MediaRepository, SyncAndCacheRepository
from proton_photo_hub.sources.base import SourceMediaItem, ThumbnailData, TimelinePage
from proton_photo_hub.sync.engine import SyncEngine, SyncScheduler


class _FakeSyncSource:
    source_key = "fake"

    def __init__(
        self,
        pages: list[TimelinePage],
        *,
        fail_on_call: int | None = None,
        barrier: threading.Event | None = None,
        started: threading.Event | None = None,
    ) -> None:
        self.pages = pages
        self.fail_on_call = fail_on_call
        self.barrier = barrier
        self.started = started
        self.calls: list[str | None] = []
        self.thumb_variants: dict[str, str] = {}

    def get_auth_status(self) -> dict[str, object]:
        return {"authenticated": True}

    def start_login(self) -> dict[str, object]:
        return {"status": "authenticated"}

    def sync_timeline(self, cursor: str | None, limit: int) -> TimelinePage:
        self.calls.append(cursor)
        if self.started is not None:
            self.started.set()
        if self.barrier is not None:
            self.barrier.wait(timeout=2.0)
        idx = int(cursor) if cursor is not None else 0
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("transient network drop")
        return self.pages[idx]

    def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
        variant = self.thumb_variants.get(uid, "type2")
        return ThumbnailData(bytes=f"thumb-{uid}".encode(), content_type="image/webp", variant=variant)

    def open_original(self, uid: str) -> BinaryIO:
        return BytesIO(f"orig-{uid}".encode())


def _item(uid: str, captured_at: str, media_type: str = "photo") -> SourceMediaItem:
    return SourceMediaItem(
        uid=uid,
        media_type=media_type,
        filename=f"{uid}.jpg",
        mime_type="image/jpeg",
        size_bytes=100,
        width=64,
        height=64,
        captured_at=captured_at,
    )


def test_sync_engine_resumes_from_persisted_cursor_and_saves_thumbnails(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    pages = [
        TimelinePage(
            items=[_item("u:1", "2024-06-02T10:00:00+00:00")],
            next_cursor="1",
            has_more=True,
        ),
        TimelinePage(
            items=[_item("u:2", "2024-06-01T10:00:00+00:00")],
            next_cursor=None,
            has_more=False,
            all_known_uids=["u:1", "u:2"],
        ),
    ]
    failing_source = _FakeSyncSource(pages, fail_on_call=2)
    failing_source.thumb_variants["u:1"] = "type1"
    engine = SyncEngine(
        db=db,
        source=failing_source,
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
    )

    with pytest.raises(RuntimeError, match="transient network drop"):
        engine.run_sync()

    sync_repo = SyncAndCacheRepository(db)
    media_repo = MediaRepository(db)
    assert sync_repo.get_sync_state("fake").cursor == "1"
    first = media_repo.get_by_uid("u:1")
    assert first is not None
    assert first.thumbnail_variant == "type1"
    assert first.thumbnail_path is not None
    assert Path(first.thumbnail_path).read_bytes() == b"thumb-u:1"

    # Resume with healthy source — must start from cursor "1" and not duplicate u:1
    healthy_source = _FakeSyncSource(pages)
    resumed_engine = SyncEngine(
        db=db,
        source=healthy_source,
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
    )
    result = resumed_engine.run_sync()
    assert result.status == "completed"
    assert result.mode == "full"
    assert healthy_source.calls == ["1"]
    assert result.synced_count == 1
    state = sync_repo.get_sync_state("fake")
    assert state.cursor is None
    assert state.last_full_sync_at is not None
    assert [m.uid for m in media_repo.list_active()] == ["u:1", "u:2"]
    db.close()


def test_sync_engine_blocks_overlapping_runs(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    started = threading.Event()
    release = threading.Event()
    source = _FakeSyncSource(
        [
            TimelinePage(
                items=[_item("u1", "2024-06-01T10:00:00+00:00")],
                next_cursor=None,
                has_more=False,
                all_known_uids=["u1"],
            )
        ],
        started=started,
        barrier=release,
    )
    engine = SyncEngine(db=db, source=source, thumbnails_dir=tmp_path / "thumbnails")

    results: list[str] = []
    worker = threading.Thread(target=lambda: results.append(engine.run_sync().status))
    worker.start()
    assert started.wait(timeout=2.0)

    overlap = engine.run_sync()
    assert overlap.status == "already_running"
    assert len(source.calls) == 1

    release.set()
    worker.join(timeout=2.0)
    assert results == ["completed"]
    db.close()


def test_sync_scheduler_runs_periodic_ticks_and_stops_cleanly(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    source = _FakeSyncSource(
        [
            TimelinePage(
                items=[_item("s1", "2024-06-01T10:00:00+00:00")],
                next_cursor=None,
                has_more=False,
                all_known_uids=["s1"],
            )
        ]
    )
    engine = SyncEngine(db=db, source=source, thumbnails_dir=tmp_path / "thumbnails")
    scheduler = SyncScheduler(engine=engine, interval_seconds=0.05)
    scheduler.start()
    deadline = time.monotonic() + 2.0
    while len(source.calls) < 1 and time.monotonic() < deadline:
        time.sleep(0.02)
    scheduler.stop()
    assert len(source.calls) >= 1
    db.close()


def test_sync_engine_reuses_existing_thumbnail_and_fires_on_page_synced(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    fetched: list[str] = []

    class _TrackingSource(_FakeSyncSource):
        def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
            fetched.append(uid)
            return super().fetch_thumbnail(uid)

    pages = [
        TimelinePage(
            items=[_item("t1", "2024-06-02T10:00:00+00:00")],
            next_cursor="1",
            has_more=True,
        ),
        TimelinePage(
            items=[_item("t2", "2024-06-01T10:00:00+00:00")],
            next_cursor=None,
            has_more=False,
            all_known_uids=["t1", "t2"],
        ),
    ]
    source = _TrackingSource(pages)
    engine = SyncEngine(db=db, source=source, thumbnails_dir=tmp_path / "thumbnails", page_size=1)
    callbacks = 0

    def _on_page() -> None:
        nonlocal callbacks
        callbacks += 1

    first = engine.run_sync(on_page_synced=_on_page)
    assert first.status == "completed"
    assert first.mode == "full"
    assert fetched == ["t1", "t2"]
    assert callbacks == 1

    # Routine incremental run stops early on page 0 since all items already have thumbnails.
    fetched.clear()
    callbacks = 0
    second = engine.run_sync(on_page_synced=_on_page)
    assert second.status == "completed"
    assert second.mode == "incremental"
    assert fetched == []
    assert callbacks == 0
    assert len(source.calls) == 3

    # Explicit full reconcile walks every page again while still reusing cached thumbnails.
    fetched.clear()
    callbacks = 0
    third = engine.run_sync(on_page_synced=_on_page, force_full=True)
    assert third.status == "completed"
    assert third.mode == "full"
    assert fetched == []
    assert callbacks == 1
    assert len(source.calls) == 5
    db.close()


def test_incremental_sync_stops_early_and_preserves_last_full_sync_at(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    pages = [
        TimelinePage(
            items=[_item("u1", "2024-06-02T10:00:00+00:00")],
            next_cursor="1",
            has_more=True,
        ),
        TimelinePage(
            items=[_item("u2", "2024-06-01T10:00:00+00:00")],
            next_cursor=None,
            has_more=False,
            all_known_uids=["u1", "u2"],
        ),
    ]
    source = _FakeSyncSource(pages)
    engine = SyncEngine(db=db, source=source, thumbnails_dir=tmp_path / "thumbnails", page_size=1)
    sync_repo = SyncAndCacheRepository(db)

    initial = engine.run_sync()
    assert initial.mode == "full"
    state_after_full = sync_repo.get_sync_state("fake")
    assert state_after_full.cursor is None
    assert state_after_full.last_full_sync_at is not None

    source.calls.clear()
    incremental = engine.run_sync()
    assert incremental.status == "completed"
    assert incremental.mode == "incremental"
    assert incremental.deleted_count == 0
    assert source.calls == [None]

    state_after_incremental = sync_repo.get_sync_state("fake")
    assert state_after_incremental.cursor is None
    assert state_after_incremental.last_full_sync_at == state_after_full.last_full_sync_at
    db.close()


def test_auto_full_reconcile_after_interval_and_manual_force_full(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    sync_repo = SyncAndCacheRepository(db)
    media_repo = MediaRepository(db)

    initial_pages = [
        TimelinePage(
            items=[_item("u1", "2024-06-02T10:00:00+00:00")],
            next_cursor="1",
            has_more=True,
        ),
        TimelinePage(
            items=[_item("u2", "2024-06-01T10:00:00+00:00")],
            next_cursor=None,
            has_more=False,
            all_known_uids=["u1", "u2"],
        ),
    ]
    engine = SyncEngine(
        db=db,
        source=_FakeSyncSource(initial_pages),
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
        reconcile_interval_hours=24,
    )
    assert engine.run_sync().mode == "full"
    assert {m.uid for m in media_repo.list_active()} == {"u1", "u2"}

    def _set_last_full(delta: timedelta) -> None:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE sync_state SET last_full_sync_at = ? WHERE source_key = 'fake'",
                ((datetime.now(UTC) - delta).isoformat(),),
            )

    # 23h after last full sync: routine incremental run stops early on all-known page 0.
    _set_last_full(timedelta(hours=23))
    recent_source = _FakeSyncSource(
        [
            TimelinePage(
                items=[_item("u1", "2024-06-02T10:00:00+00:00")],
                next_cursor="1",
                has_more=True,
            ),
            TimelinePage(
                items=[],
                next_cursor=None,
                has_more=False,
                all_known_uids=["u1"],
            ),
        ]
    )
    incremental = SyncEngine(
        db=db,
        source=recent_source,
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
        reconcile_interval_hours=24,
    ).run_sync()
    assert incremental.mode == "incremental"
    assert recent_source.calls == [None]
    assert media_repo.get_by_uid("u2").deleted_at is None

    # 25h after last full sync: automatic full reconciliation walks both pages and deletes u2.
    _set_last_full(timedelta(hours=25))
    reconcile_source = _FakeSyncSource(
        [
            TimelinePage(
                items=[_item("u1", "2024-06-02T10:00:00+00:00")],
                next_cursor="1",
                has_more=True,
            ),
            TimelinePage(
                items=[],
                next_cursor=None,
                has_more=False,
                all_known_uids=["u1"],
            ),
        ]
    )
    reconciled = SyncEngine(
        db=db,
        source=reconcile_source,
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
        reconcile_interval_hours=24,
    ).run_sync()
    assert reconciled.mode == "full"
    assert reconciled.deleted_count == 1
    assert reconcile_source.calls == [None, "1"]
    assert media_repo.get_by_uid("u2").deleted_at is not None
    refreshed_state = sync_repo.get_sync_state("fake")
    assert refreshed_state.last_full_sync_at is not None
    assert datetime.fromisoformat(refreshed_state.last_full_sync_at) > datetime.now(UTC) - timedelta(
        minutes=1
    )

    # Manual force_full runs immediately even though last_full_sync_at is recent.
    _set_last_full(timedelta(hours=23))
    forced_source = _FakeSyncSource(
        [
            TimelinePage(
                items=[_item("u1", "2024-06-02T10:00:00+00:00")],
                next_cursor="1",
                has_more=True,
            ),
            TimelinePage(
                items=[],
                next_cursor=None,
                has_more=False,
                all_known_uids=[],
            ),
        ]
    )
    forced = SyncEngine(
        db=db,
        source=forced_source,
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
        reconcile_interval_hours=24,
    ).run_sync(force_full=True)
    assert forced.mode == "full"
    assert forced.deleted_count == 1
    assert forced_source.calls == [None, "1"]
    assert media_repo.get_by_uid("u1").deleted_at is not None
    db.close()


def test_interrupted_non_null_cursor_finishes_full_walk_instead_of_stopping_early(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    seed_pages = [
        TimelinePage(
            items=[_item("u1", "2024-06-02T10:00:00+00:00")],
            next_cursor="1",
            has_more=True,
        ),
        TimelinePage(
            items=[_item("u2", "2024-06-01T10:00:00+00:00")],
            next_cursor=None,
            has_more=False,
            all_known_uids=["u1", "u2"],
        ),
    ]
    SyncEngine(
        db=db,
        source=_FakeSyncSource(seed_pages),
        thumbnails_dir=tmp_path / "thumbnails",
        page_size=1,
    ).run_sync()
    sync_repo = SyncAndCacheRepository(db)
    sync_repo.save_cursor("fake", "1")

    resume_source = _FakeSyncSource(
        [
            seed_pages[0],
            TimelinePage(
                items=[_item("u2", "2024-06-01T10:00:00+00:00")],
                next_cursor="2",
                has_more=True,
            ),
            TimelinePage(
                items=[],
                next_cursor=None,
                has_more=False,
                all_known_uids=["u1", "u2"],
            ),
        ]
    )
    resumed = SyncEngine(
        db=db, source=resume_source, thumbnails_dir=tmp_path / "thumbnails", page_size=1
    ).run_sync()
    assert resumed.mode == "full"
    assert resume_source.calls == ["1", "2"]
    assert sync_repo.get_sync_state("fake").cursor is None

    # Explicit force_full=True resets a saved non-null interrupted cursor and walks from page 0.
    sync_repo.save_cursor("fake", "1")
    reset_source = _FakeSyncSource(seed_pages)
    forced = SyncEngine(
        db=db, source=reset_source, thumbnails_dir=tmp_path / "thumbnails", page_size=1
    ).run_sync(force_full=True)
    assert forced.mode == "full"
    assert reset_source.calls == [None, "1"]
    assert sync_repo.get_sync_state("fake").cursor is None
    db.close()
