"""Sync cursor and LRU original cache repository."""

from __future__ import annotations

import sqlite3

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import OriginalCacheEntry, SyncStateRecord
from proton_photo_hub.db.repos.common import utc_now


def _row_to_cache_entry(row: sqlite3.Row) -> OriginalCacheEntry:
    return OriginalCacheEntry(
        media_id=int(row["media_id"]),
        file_path=str(row["file_path"]),
        size_bytes=int(row["size_bytes"]),
        last_accessed_at=str(row["last_accessed_at"]),
        cached_at=str(row["cached_at"]),
    )


class SyncAndCacheRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def get_sync_state(self, source_key: str) -> SyncStateRecord:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM sync_state WHERE source_key = ?", (source_key,)
            ).fetchone()
            if row is None:
                return SyncStateRecord(
                    source_key=source_key,
                    cursor=None,
                    last_sync_at=None,
                    last_error=None,
                    last_full_sync_at=None,
                )
            return SyncStateRecord(
                source_key=str(row["source_key"]),
                cursor=row["cursor"],
                last_sync_at=row["last_sync_at"],
                last_error=row["last_error"],
                last_full_sync_at=row["last_full_sync_at"],
            )

    def save_cursor(
        self,
        source_key: str,
        cursor: str | None,
        *,
        last_error: str | None = None,
        mark_full_sync: bool = False,
    ) -> None:
        now = utc_now()
        full_sync_at = now if mark_full_sync else None
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (
                    source_key, cursor, last_sync_at, last_error, last_full_sync_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(source_key) DO UPDATE SET
                    cursor = excluded.cursor,
                    last_sync_at = excluded.last_sync_at,
                    last_error = excluded.last_error,
                    last_full_sync_at = CASE
                        WHEN ? THEN excluded.last_full_sync_at
                        ELSE sync_state.last_full_sync_at
                    END
                """,
                (
                    source_key,
                    cursor,
                    now,
                    last_error,
                    full_sync_at,
                    1 if mark_full_sync else 0,
                ),
            )

    def upsert_cache_entry(self, media_id: int, file_path: str, *, size_bytes: int) -> None:
        now = utc_now()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO original_cache (
                    media_id, file_path, size_bytes, last_accessed_at, cached_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    file_path = excluded.file_path,
                    size_bytes = excluded.size_bytes,
                    last_accessed_at = excluded.last_accessed_at
                """,
                (media_id, file_path, size_bytes, now, now),
            )

    def get_cache_entry(self, media_id: int) -> OriginalCacheEntry | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM original_cache WHERE media_id = ?", (media_id,)
            ).fetchone()
            return _row_to_cache_entry(row) if row is not None else None

    def touch_cache_entry(self, media_id: int, *, accessed_at: str | None = None) -> None:
        ts = accessed_at or utc_now()
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE original_cache SET last_accessed_at = ? WHERE media_id = ?",
                (ts, media_id),
            )

    def total_cache_bytes(self) -> int:
        with self._db.read() as conn:
            val = conn.execute(
                "SELECT COALESCE(SUM(size_bytes), 0) FROM original_cache"
            ).fetchone()[0]
            return int(val)

    def list_cache_entries_lru(self) -> list[OriginalCacheEntry]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM original_cache ORDER BY last_accessed_at ASC, media_id ASC"
            ).fetchall()
            return [_row_to_cache_entry(row) for row in rows]

    def delete_cache_entry(self, media_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM original_cache WHERE media_id = ?", (media_id,))
