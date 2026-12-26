"""On-demand full-resolution original streaming with bounded LRU disk cache."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Self

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import MediaRepository, SyncAndCacheRepository
from proton_photo_hub.sources.base import MediaSource


def safe_uid_relpath(uid: str, suffix: str = "") -> Path:
    digest = hashlib.sha256(uid.encode("utf-8")).hexdigest()
    return Path(digest[:2]) / f"{digest}{suffix}"


class _CachingStreamReader:
    """Tee-streams upstream bytes directly to callers while caching up to ``max_bytes``."""

    def __init__(
        self,
        *,
        src: BinaryIO,
        tmp_path: Path,
        tmp_fd: int,
        cache: OriginalCacheService,
        media_id: int,
        uid: str,
    ) -> None:
        self._src = src
        self._tmp_path = tmp_path
        self._tmp_fh: BinaryIO | None = os.fdopen(tmp_fd, "wb")
        self._cache = cache
        self._media_id = media_id
        self._uid = uid
        self._written = 0
        self._caching = True
        self._eof = False
        self._closed = False

    def _abort_caching(self) -> None:
        if self._tmp_fh is not None:
            try:
                self._tmp_fh.close()
            finally:
                self._tmp_fh = None
        self._tmp_path.unlink(missing_ok=True)
        self._caching = False

    def _commit_cache(self) -> None:
        if not self._caching or self._tmp_fh is None:
            return
        self._tmp_fh.close()
        self._tmp_fh = None
        self._caching = False
        self._cache._commit_temp_file(
            media_id=self._media_id,
            uid=self._uid,
            tmp_path=self._tmp_path,
            size_bytes=self._written,
        )

    def read(self, size: int = -1) -> bytes:
        if self._closed or self._eof:
            return b""
        if size == 0:
            return b""
        if size < 0:
            parts: list[bytes] = []
            while True:
                chunk = self._read_one(-1)
                if not chunk:
                    break
                parts.append(chunk)
            return b"".join(parts)
        return self._read_one(size)

    def _read_one(self, size: int) -> bytes:
        try:
            chunk = self._src.read(size)
        except BaseException:
            self._abort_caching()
            self.close()
            raise

        if not chunk:
            self._eof = True
            self._commit_cache()
            return b""

        if self._caching and self._tmp_fh is not None:
            next_size = self._written + len(chunk)
            if next_size > self._cache.max_bytes:
                self._abort_caching()
            else:
                try:
                    self._tmp_fh.write(chunk)
                    self._written = next_size
                except OSError:
                    self._abort_caching()

        return chunk

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._src.close()
        finally:
            if not self._eof or self._tmp_fh is not None:
                self._abort_caching()


class OriginalCacheService:
    """Caches full-resolution Media Items on demand up to ``max_bytes`` (LRU)."""

    def __init__(
        self,
        *,
        db: Database,
        source: MediaSource,
        cache_dir: Path,
        max_bytes: int,
    ) -> None:
        self._db = db
        self._source = source
        self.cache_dir = cache_dir
        self.max_bytes = max_bytes
        self._media_repo = MediaRepository(db)
        self._cache_repo = SyncAndCacheRepository(db)
        self._lock = threading.RLock()
        self._uid_locks: dict[str, threading.Lock] = {}
        self._seq = 0
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_uid_lock(self, uid: str) -> threading.Lock:
        with self._lock:
            lock = self._uid_locks.get(uid)
            if lock is None:
                lock = threading.Lock()
                self._uid_locks[uid] = lock
            return lock

    def _monotonic_timestamp(self) -> str:
        # Microsecond precision plus sequence guarantees deterministic LRU ordering.
        with self._lock:
            self._seq += 1
            now = datetime.now(UTC)
            return f"{now.isoformat()}#{self._seq:012d}"

    def _commit_temp_file(
        self,
        *,
        media_id: int,
        uid: str,
        tmp_path: Path,
        size_bytes: int,
    ) -> None:
        if size_bytes > self.max_bytes:
            tmp_path.unlink(missing_ok=True)
            return
        target_path = self.cache_dir / safe_uid_relpath(uid)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._evict_until_fits(size_bytes)
            tmp_path.replace(target_path)
            self._cache_repo.upsert_cache_entry(
                media_id,
                str(target_path),
                size_bytes=size_bytes,
            )
            self._cache_repo.touch_cache_entry(
                media_id, accessed_at=self._monotonic_timestamp()
            )

    def is_cached(self, uid: str) -> bool:
        item = self._media_repo.get_by_uid(uid)
        if item is None or item.deleted_at is not None:
            return False
        existing = self._cache_repo.get_cache_entry(item.id)
        return existing is not None and Path(existing.file_path).exists()

    def get_cached_file_path(self, uid: str) -> Path | None:
        item = self._media_repo.get_by_uid(uid)
        if item is None or item.deleted_at is not None:
            return None
        with self._lock:
            existing = self._cache_repo.get_cache_entry(item.id)
            if existing is None:
                return None
            cached_path = Path(existing.file_path)
            if cached_path.exists():
                self._cache_repo.touch_cache_entry(
                    item.id, accessed_at=self._monotonic_timestamp()
                )
                return cached_path
            self._cache_repo.delete_cache_entry(item.id)
            return None

    def open_original(self, uid: str) -> BinaryIO:
        item = self._media_repo.get_by_uid(uid)
        if item is None or item.deleted_at is not None:
            raise FileNotFoundError(f"Active media item not found: {uid}")

        cached_path = self.get_cached_file_path(uid)
        if cached_path is not None:
            try:
                return cached_path.open("rb")
            except FileNotFoundError:
                self._cache_repo.delete_cache_entry(item.id)

        src = self._source.open_original(uid)
        try:
            fd, tmp_name = tempfile.mkstemp(dir=self.cache_dir, prefix=".tmp-")
        except BaseException:
            src.close()
            raise
        return _CachingStreamReader(  # type: ignore[return-value]
            src=src,
            tmp_path=Path(tmp_name),
            tmp_fd=fd,
            cache=self,
            media_id=item.id,
            uid=uid,
        )

    def ensure_local_file(self, uid: str) -> tuple[Path, bool]:
        """Return ``(local_path, is_temp)`` for seekable tools such as ``ffmpeg``."""
        item = self._media_repo.get_by_uid(uid)
        if item is None or item.deleted_at is not None:
            raise FileNotFoundError(f"Active media item not found: {uid}")

        cached_path = self.get_cached_file_path(uid)
        if cached_path is not None:
            return cached_path, False

        with self._get_uid_lock(uid):
            cached_path = self.get_cached_file_path(uid)
            if cached_path is not None:
                return cached_path, False

            src = self._source.open_original(uid)
            tmp_path: Path | None = None
            tmp_fh: BinaryIO | None = None
            written = 0
            try:
                fd, tmp_name = tempfile.mkstemp(
                    dir=self.cache_dir, prefix=".transcode-src-"
                )
                tmp_path = Path(tmp_name)
                tmp_fh = os.fdopen(fd, "wb")
                while True:
                    chunk = src.read(64 * 1024)
                    if not chunk:
                        break
                    tmp_fh.write(chunk)
                    written += len(chunk)
                tmp_fh.close()
                tmp_fh = None
            except BaseException:
                if tmp_fh is not None:
                    try:
                        tmp_fh.close()
                    finally:
                        tmp_fh = None
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)
                raise
            finally:
                src.close()

            assert tmp_path is not None
            if written <= self.max_bytes:
                self._commit_temp_file(
                    media_id=item.id,
                    uid=uid,
                    tmp_path=tmp_path,
                    size_bytes=written,
                )
                return self.cache_dir / safe_uid_relpath(uid), False
            return tmp_path, True

    def _evict_until_fits(self, incoming_bytes: int) -> None:
        total = self._cache_repo.total_cache_bytes()
        if total + incoming_bytes <= self.max_bytes:
            return
        for entry in self._cache_repo.list_cache_entries_lru():
            if total + incoming_bytes <= self.max_bytes:
                break
            Path(entry.file_path).unlink(missing_ok=True)
            self._cache_repo.delete_cache_entry(entry.media_id)
            total -= entry.size_bytes

    def stats(self) -> dict[str, int]:
        entries = self._cache_repo.list_cache_entries_lru()
        return {
            "total_bytes": sum(entry.size_bytes for entry in entries),
            "max_bytes": self.max_bytes,
            "item_count": len(entries),
        }
