"""Resumable single-flight sync engine, periodic scheduler, and deletion reconciliation."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    MediaRepository,
    PeopleRepository,
    SyncAndCacheRepository,
)
from proton_photo_hub.sources.base import MediaSource
from proton_photo_hub.sources.proton_sidecar import SidecarRequestError
from proton_photo_hub.sync.cache import safe_uid_relpath

logger = logging.getLogger(__name__)

SyncStatus = Literal["completed", "already_running", "error"]
SyncMode = Literal["incremental", "full"]

_MIME_TO_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def thumbnail_suffix_for_mime(content_type: str | None) -> str:
    if not content_type:
        return ".webp"
    base_type = content_type.split(";", 1)[0].strip().lower()
    return _MIME_TO_SUFFIX.get(base_type, ".webp")


@dataclass(frozen=True)
class SyncResult:
    status: SyncStatus
    synced_count: int = 0
    deleted_count: int = 0
    error: str | None = None
    mode: SyncMode = "full"


def _parse_utc_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


class SyncEngine:
    """Pulls timeline metadata and thumbnails read-only from a ``MediaSource``."""

    def __init__(
        self,
        *,
        db: Database,
        source: MediaSource,
        thumbnails_dir: Path,
        page_size: int = 100,
        on_media_soft_deleted: Callable[[list[int]], None] | None = None,
        reconcile_interval_hours: float = 24.0,
    ) -> None:
        self._db = db
        self._source = source
        self.thumbnails_dir = thumbnails_dir
        self.page_size = page_size
        self._on_media_soft_deleted = on_media_soft_deleted
        self.reconcile_interval_hours = reconcile_interval_hours
        self._media_repo = MediaRepository(db)
        self._people_repo = PeopleRepository(db)
        self._sync_repo = SyncAndCacheRepository(db)
        self._run_lock = threading.Lock()
        self.thumbnails_dir.mkdir(parents=True, exist_ok=True)

    @property
    def is_running(self) -> bool:
        return self._run_lock.locked()

    def _store_thumbnail(self, uid: str) -> tuple[str | None, str | None]:
        thumb = self._source.fetch_thumbnail(uid)
        if thumb is None:
            return None, None
        suffix = thumbnail_suffix_for_mime(thumb.content_type)
        path = self.thumbnails_dir / safe_uid_relpath(uid, suffix=suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(f"{suffix}.tmp")
        tmp_path.write_bytes(thumb.bytes)
        tmp_path.replace(path)
        return str(path), thumb.variant

    def _reconcile_deletions(self, all_known_uids: list[str]) -> int:
        known = set(all_known_uids)
        active = self._media_repo.list_active_uids()
        missing = sorted(active - known)
        deleted_count = 0
        affected_people: set[int] = set()
        for uid in missing:
            existing = self._media_repo.get_by_uid(uid)
            if existing is None:
                continue
            for det in self._people_repo.list_detections_for_media(existing.id):
                if det.person_id is not None:
                    affected_people.add(det.person_id)
            if existing.thumbnail_path:
                Path(existing.thumbnail_path).unlink(missing_ok=True)
            cache_entry = self._sync_repo.get_cache_entry(existing.id)
            if cache_entry is not None:
                Path(cache_entry.file_path).unlink(missing_ok=True)
            self._media_repo.soft_delete(uid)
            deleted_count += 1
        if affected_people and self._on_media_soft_deleted is not None:
            self._on_media_soft_deleted(sorted(affected_people))
        return deleted_count

    def _should_full_reconcile(self, *, force_full: bool, last_full_sync_at: str | None) -> bool:
        if force_full or last_full_sync_at is None:
            return True
        try:
            last_full = _parse_utc_iso(last_full_sync_at)
        except ValueError:
            logger.warning(
                "Invalid last_full_sync_at value %r; forcing full reconcile", last_full_sync_at
            )
            return True
        elapsed = datetime.now(UTC) - last_full
        return elapsed >= timedelta(hours=self.reconcile_interval_hours)

    def run_sync(
        self,
        *,
        on_page_synced: Callable[[], None] | None = None,
        force_full: bool = False,
    ) -> SyncResult:
        if not self._run_lock.acquire(blocking=False):
            return SyncResult(status="already_running")

        synced_count = 0
        deleted_count = 0
        state = self._sync_repo.get_sync_state(self._source.source_key)
        cursor = None if force_full else state.cursor
        is_full = bool(
            cursor is not None
            or self._should_full_reconcile(
                force_full=force_full, last_full_sync_at=state.last_full_sync_at
            )
        )
        try:
            while True:
                page = self._source.sync_timeline(cursor=cursor, limit=self.page_size)
                page_new_count = 0
                for item in page.items:
                    existing = self._media_repo.get_by_uid(item.uid)
                    needs_refresh = (
                        existing is None
                        or existing.deleted_at is not None
                        or not (
                            existing.thumbnail_path and Path(existing.thumbnail_path).exists()
                        )
                    )
                    if needs_refresh:
                        page_new_count += 1
                        thumb_path, thumb_variant = self._store_thumbnail(item.uid)
                    else:
                        thumb_path, thumb_variant = (
                            existing.thumbnail_path,
                            existing.thumbnail_variant,
                        )
                    self._media_repo.upsert(
                        uid=item.uid,
                        media_type=item.media_type,
                        filename=item.filename,
                        mime_type=item.mime_type,
                        size_bytes=item.size_bytes,
                        width=item.width,
                        height=item.height,
                        duration_seconds=item.duration_seconds,
                        camera_model=item.camera_model,
                        latitude=item.latitude,
                        longitude=item.longitude,
                        proton_tags=item.tags,
                        captured_at=item.captured_at,
                        thumbnail_path=thumb_path,
                        thumbnail_variant=thumb_variant,
                    )
                    synced_count += 1

                if not is_full and page.has_more and page_new_count == 0:
                    self._sync_repo.save_cursor(self._source.source_key, None)
                    return SyncResult(
                        status="completed",
                        synced_count=synced_count,
                        deleted_count=0,
                        mode="incremental",
                    )

                if page.has_more:
                    cursor = page.next_cursor
                    self._sync_repo.save_cursor(self._source.source_key, cursor)
                    if on_page_synced is not None:
                        try:
                            on_page_synced()
                        except Exception:
                            logger.exception("Incremental post-page indexing failed")
                    continue

                if page.all_known_uids is not None:
                    deleted_count = self._reconcile_deletions(page.all_known_uids)

                self._sync_repo.save_cursor(
                    self._source.source_key, None, mark_full_sync=True
                )
                return SyncResult(
                    status="completed",
                    synced_count=synced_count,
                    deleted_count=deleted_count,
                    mode="full",
                )
        except Exception as exc:
            self._sync_repo.save_cursor(self._source.source_key, cursor, last_error=str(exc))
            raise
        finally:
            self._run_lock.release()


class SyncScheduler:
    """Runs the configured sync pipeline periodically on a background daemon thread."""

    def __init__(
        self,
        *,
        engine: SyncEngine,
        interval_seconds: float,
        run_fn: Callable[[], object] | None = None,
    ) -> None:
        self._engine = engine
        self._interval_seconds = interval_seconds
        self._run_fn = run_fn or engine.run_sync
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="hub-sync-scheduler", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.wait(timeout=self._interval_seconds):
            try:
                self._run_fn()
            except SidecarRequestError as exc:
                if exc.status_code == 401:
                    logger.info("Scheduled sync skipped: %s", exc.detail)
                else:
                    logger.warning("Scheduled sync tick failed (%s): %s", exc.status_code, exc.detail)
            except Exception:
                logger.exception("Scheduled sync tick failed")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
