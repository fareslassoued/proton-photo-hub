"""Collections and auto-generated Events repository."""

from __future__ import annotations

import sqlite3

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import CollectionRecord, EventRecord
from proton_photo_hub.db.repos.common import utc_now


def _row_to_collection(row: sqlite3.Row) -> CollectionRecord:
    return CollectionRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        kind=row["kind"],
        smart_query=row["smart_query"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_event(row: sqlite3.Row) -> EventRecord:
    row_keys = row.keys()
    cover_uid = row["cover_uid"] if "cover_uid" in row_keys else None
    return EventRecord(
        id=int(row["id"]),
        event_key=str(row["event_key"]),
        title=str(row["title"]),
        custom_title=row["custom_title"],
        start_at=str(row["start_at"]),
        end_at=str(row["end_at"]),
        item_count=int(row["item_count"]),
        cover_media_id=row["cover_media_id"],
        updated_at=str(row["updated_at"]),
        cover_uid=cover_uid,
    )


class GroupingRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_collection(
        self, name: str, *, kind: str, smart_query: str | None = None
    ) -> CollectionRecord:
        now = utc_now()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO collections (name, kind, smart_query, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name.strip(), kind, smart_query, now, now),
            )
            collection_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM collections WHERE id = ?", (collection_id,)
            ).fetchone()
            assert row is not None
            return _row_to_collection(row)

    def get_collection(self, collection_id: int) -> CollectionRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM collections WHERE id = ?", (collection_id,)
            ).fetchone()
            return _row_to_collection(row) if row is not None else None

    def list_collections(self) -> list[CollectionRecord]:
        with self._db.read() as conn:
            rows = conn.execute("SELECT * FROM collections ORDER BY name ASC, id ASC").fetchall()
            return [_row_to_collection(row) for row in rows]

    def update_collection(
        self, collection_id: int, *, name: str | None = None, smart_query: str | None = None
    ) -> CollectionRecord | None:
        existing = self.get_collection(collection_id)
        if existing is None:
            return None
        new_name = name.strip() if name is not None else existing.name
        new_query = smart_query if smart_query is not None else existing.smart_query
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE collections SET name = ?, smart_query = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_query, utc_now(), collection_id),
            )
            row = conn.execute(
                "SELECT * FROM collections WHERE id = ?", (collection_id,)
            ).fetchone()
            return _row_to_collection(row) if row is not None else None

    def delete_collection(self, collection_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))

    def add_collection_item(self, collection_id: int, media_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO collection_items (collection_id, media_id, added_at)
                VALUES (?, ?, ?)
                """,
                (collection_id, media_id, utc_now()),
            )

    def remove_collection_item(self, collection_id: int, media_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM collection_items WHERE collection_id = ? AND media_id = ?",
                (collection_id, media_id),
            )

    def list_collection_media_ids(self, collection_id: int) -> list[int]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT ci.media_id
                FROM collection_items ci
                JOIN media_items m ON m.id = ci.media_id
                WHERE ci.collection_id = ? AND m.deleted_at IS NULL
                ORDER BY m.captured_at DESC, m.uid ASC
                """,
                (collection_id,),
            ).fetchall()
            return [int(row["media_id"]) for row in rows]

    def upsert_event(
        self,
        *,
        event_key: str,
        title: str,
        start_at: str,
        end_at: str,
        item_count: int,
        cover_media_id: int | None,
        media_ids: list[int],
    ) -> EventRecord:
        now = utc_now()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO events (
                    event_key, title, custom_title, start_at, end_at,
                    item_count, cover_media_id, updated_at
                ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?)
                ON CONFLICT(event_key) DO UPDATE SET
                    title = excluded.title,
                    start_at = excluded.start_at,
                    end_at = excluded.end_at,
                    item_count = excluded.item_count,
                    cover_media_id = excluded.cover_media_id,
                    updated_at = excluded.updated_at
                """,
                (event_key, title, start_at, end_at, item_count, cover_media_id, now),
            )
            row = conn.execute(
                "SELECT * FROM events WHERE event_key = ?", (event_key,)
            ).fetchone()
            assert row is not None
            event_id = int(row["id"])
            conn.execute("DELETE FROM event_items WHERE event_id = ?", (event_id,))
            conn.executemany(
                "INSERT INTO event_items (event_id, media_id) VALUES (?, ?)",
                [(event_id, media_id) for media_id in media_ids],
            )
            return _row_to_event(row)

    def delete_stale_events(self, valid_keys: set[str]) -> None:
        with self._db.transaction() as conn:
            if not valid_keys:
                conn.execute("DELETE FROM events")
                return
            placeholders = ",".join("?" for _ in valid_keys)
            conn.execute(
                f"DELETE FROM events WHERE event_key NOT IN ({placeholders})",
                list(valid_keys),
            )

    def get_event_by_key(self, event_key: str) -> EventRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT e.*, m.uid AS cover_uid
                FROM events e
                LEFT JOIN media_items m
                    ON m.id = e.cover_media_id AND m.deleted_at IS NULL
                WHERE e.event_key = ?
                """,
                (event_key,),
            ).fetchone()
            return _row_to_event(row) if row is not None else None

    def get_event(self, event_id: int) -> EventRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT e.*, m.uid AS cover_uid
                FROM events e
                LEFT JOIN media_items m
                    ON m.id = e.cover_media_id AND m.deleted_at IS NULL
                WHERE e.id = ?
                """,
                (event_id,),
            ).fetchone()
            return _row_to_event(row) if row is not None else None

    def list_events(self) -> list[EventRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT e.*, m.uid AS cover_uid
                FROM events e
                LEFT JOIN media_items m
                    ON m.id = e.cover_media_id AND m.deleted_at IS NULL
                ORDER BY e.start_at DESC, e.id ASC
                """
            ).fetchall()
            return [_row_to_event(row) for row in rows]

    def list_events_page(
        self,
        *,
        limit: int = 40,
        offset: int = 0,
        year: int | None = None,
        query: str | None = None,
    ) -> tuple[list[EventRecord], int, list[int]]:
        clauses: list[str] = []
        params: list[object] = []
        if year is not None:
            clauses.append("CAST(strftime('%Y', e.start_at) AS INTEGER) = ?")
            params.append(year)
        cleaned_query = query.strip() if query else ""
        if cleaned_query:
            escaped = (
                cleaned_query.lower()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            clauses.append(
                "(LOWER(COALESCE(e.custom_title, e.title)) LIKE ? ESCAPE '\\' "
                "OR LOWER(e.title) LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern, pattern])
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._db.read() as conn:
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM events e{where}", params
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT e.*, m.uid AS cover_uid
                FROM events e
                LEFT JOIN media_items m
                    ON m.id = e.cover_media_id AND m.deleted_at IS NULL
                {where}
                ORDER BY e.start_at DESC, e.id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()
            year_rows = conn.execute(
                """
                SELECT DISTINCT CAST(strftime('%Y', start_at) AS INTEGER) AS year
                FROM events
                WHERE start_at IS NOT NULL
                ORDER BY year DESC
                """
            ).fetchall()
        years = [int(row["year"]) for row in year_rows if row["year"] is not None]
        return [_row_to_event(row) for row in rows], total, years

    def list_events_with_media_ids(self) -> list[tuple[EventRecord, set[int]]]:
        with self._db.read() as conn:
            event_rows = conn.execute(
                "SELECT * FROM events ORDER BY start_at DESC, id ASC"
            ).fetchall()
            item_rows = conn.execute("SELECT event_id, media_id FROM event_items").fetchall()
        membership: dict[int, set[int]] = {}
        for item_row in item_rows:
            membership.setdefault(int(item_row["event_id"]), set()).add(int(item_row["media_id"]))
        return [
            (_row_to_event(row), membership.get(int(row["id"]), set()))
            for row in event_rows
        ]

    def set_event_custom_title(self, event_id: int, custom_title: str | None) -> EventRecord | None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE events SET custom_title = ?, updated_at = ? WHERE id = ?",
                (custom_title, utc_now(), event_id),
            )
            row = conn.execute(
                """
                SELECT e.*, m.uid AS cover_uid
                FROM events e
                LEFT JOIN media_items m
                    ON m.id = e.cover_media_id AND m.deleted_at IS NULL
                WHERE e.id = ?
                """,
                (event_id,),
            ).fetchone()
            return _row_to_event(row) if row is not None else None

    def list_event_media_ids(self, event_id: int) -> list[int]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT ei.media_id
                FROM event_items ei
                JOIN media_items m ON m.id = ei.media_id
                WHERE ei.event_id = ? AND m.deleted_at IS NULL
                ORDER BY m.captured_at DESC, m.uid ASC
                """,
                (event_id,),
            ).fetchall()
            return [int(row["media_id"]) for row in rows]
