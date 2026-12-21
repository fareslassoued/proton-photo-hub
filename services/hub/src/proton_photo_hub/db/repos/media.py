"""Media item repository."""

from __future__ import annotations

import json
import sqlite3

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import MediaItemRecord
from proton_photo_hub.db.repos.common import utc_now


def _parse_tags(raw: object) -> tuple[str, ...]:
    if not raw or not isinstance(raw, str):
        return ()
    try:
        parsed = json.loads(raw)
    except ValueError:
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(str(tag) for tag in parsed if isinstance(tag, str) and tag)


def _row_to_media(row: sqlite3.Row) -> MediaItemRecord:
    return MediaItemRecord(
        id=int(row["id"]),
        uid=str(row["uid"]),
        media_type=row["media_type"],
        filename=str(row["filename"]),
        mime_type=row["mime_type"],
        size_bytes=row["size_bytes"],
        width=row["width"],
        height=row["height"],
        captured_at=str(row["captured_at"]),
        thumbnail_path=row["thumbnail_path"],
        thumbnail_variant=row["thumbnail_variant"],
        indexed_status=row["indexed_status"],
        indexed_model_version=row["indexed_model_version"],
        indexed_error=row["indexed_error"],
        deleted_at=row["deleted_at"],
        synced_at=str(row["synced_at"]),
        duration_seconds=row["duration_seconds"],
        camera_model=row["camera_model"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        proton_tags=_parse_tags(row["proton_tags_json"]),
        ocr_text=row["ocr_text"],
        ocr_status=str(row["ocr_status"]),
    )


class MediaRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(
        self,
        *,
        uid: str,
        media_type: str,
        filename: str,
        mime_type: str | None = None,
        size_bytes: int | None = None,
        width: int | None = None,
        height: int | None = None,
        captured_at: str,
        thumbnail_path: str | None = None,
        thumbnail_variant: str | None = None,
        duration_seconds: float | None = None,
        camera_model: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        proton_tags: list[str] | tuple[str, ...] | None = None,
    ) -> MediaItemRecord:
        now = utc_now()
        tags_list = sorted({str(t).strip().lower() for t in (proton_tags or ()) if str(t).strip()})
        tags_json = json.dumps(tags_list)
        initial_ocr_status = "skipped" if media_type == "video" else "pending"
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO media_items (
                    uid, media_type, filename, mime_type, size_bytes, width, height,
                    duration_seconds, camera_model, latitude, longitude, proton_tags_json,
                    captured_at, thumbnail_path, thumbnail_variant, ocr_status,
                    deleted_at, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(uid) DO UPDATE SET
                    media_type = excluded.media_type,
                    filename = excluded.filename,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    width = COALESCE(excluded.width, media_items.width),
                    height = COALESCE(excluded.height, media_items.height),
                    duration_seconds = COALESCE(
                        excluded.duration_seconds, media_items.duration_seconds
                    ),
                    camera_model = COALESCE(excluded.camera_model, media_items.camera_model),
                    latitude = COALESCE(excluded.latitude, media_items.latitude),
                    longitude = COALESCE(excluded.longitude, media_items.longitude),
                    proton_tags_json = CASE
                        WHEN excluded.proton_tags_json != '[]' THEN excluded.proton_tags_json
                        ELSE media_items.proton_tags_json
                    END,
                    captured_at = excluded.captured_at,
                    thumbnail_path = COALESCE(excluded.thumbnail_path, media_items.thumbnail_path),
                    thumbnail_variant = COALESCE(
                        excluded.thumbnail_variant, media_items.thumbnail_variant
                    ),
                    deleted_at = NULL,
                    synced_at = excluded.synced_at
                """,
                (
                    uid,
                    media_type,
                    filename,
                    mime_type,
                    size_bytes,
                    width,
                    height,
                    duration_seconds,
                    camera_model,
                    latitude,
                    longitude,
                    tags_json,
                    captured_at,
                    thumbnail_path,
                    thumbnail_variant,
                    initial_ocr_status,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM media_items WHERE uid = ?", (uid,)).fetchone()
            assert row is not None
            return _row_to_media(row)

    def get_by_uid(self, uid: str) -> MediaItemRecord | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM media_items WHERE uid = ?", (uid,)).fetchone()
            return _row_to_media(row) if row is not None else None

    def get_by_id(self, media_id: int) -> MediaItemRecord | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
            return _row_to_media(row) if row is not None else None

    def list_active(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
        media_type: str | None = None,
    ) -> list[MediaItemRecord]:
        clauses = ["deleted_at IS NULL"]
        params: list[object] = []
        if media_type is not None:
            clauses.append("media_type = ?")
            params.append(media_type)
        sql = (
            f"SELECT * FROM media_items WHERE {' AND '.join(clauses)} "
            "ORDER BY captured_at DESC, uid ASC"
        )
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        with self._db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_media(row) for row in rows]

    def count_active(self, *, media_type: str | None = None) -> int:
        clauses = ["deleted_at IS NULL"]
        params: list[object] = []
        if media_type is not None:
            clauses.append("media_type = ?")
            params.append(media_type)
        sql = f"SELECT COUNT(*) FROM media_items WHERE {' AND '.join(clauses)}"
        with self._db.read() as conn:
            return int(conn.execute(sql, params).fetchone()[0])

    def list_active_uids(self) -> set[str]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT uid FROM media_items WHERE deleted_at IS NULL"
            ).fetchall()
            return {str(row["uid"]) for row in rows}

    def list_pending_index(
        self,
        *,
        model_version: str,
        media_type: str | None = "photo",
        limit: int = 100,
        include_skipped_videos_with_thumbnails: bool = False,
    ) -> list[MediaItemRecord]:
        status_clause = (
            "(indexed_status = 'pending' "
            "OR (indexed_status = 'indexed' AND indexed_model_version != ?)"
        )
        if include_skipped_videos_with_thumbnails:
            status_clause += (
                " OR (media_type = 'video' AND indexed_status = 'skipped' "
                "AND thumbnail_path IS NOT NULL AND thumbnail_path != '')"
            )
        status_clause += ")"
        clauses = ["deleted_at IS NULL", status_clause]
        params: list[object] = [model_version]
        if media_type is not None:
            clauses.append("media_type = ?")
            params.append(media_type)
        params.append(limit)
        sql = (
            f"SELECT * FROM media_items WHERE {' AND '.join(clauses)} "
            "ORDER BY captured_at DESC, uid ASC LIMIT ?"
        )
        with self._db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_media(row) for row in rows]

    def get_index_counts(self) -> dict[str, object]:
        statuses = ("pending", "indexed", "skipped", "failed")
        counts: dict[str, object] = {
            media_type: {status: 0 for status in statuses}
            for media_type in ("photo", "video")
        }
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT media_type, indexed_status, COUNT(*) AS cnt
                FROM media_items
                WHERE deleted_at IS NULL
                GROUP BY media_type, indexed_status
                """
            ).fetchall()
            for row in rows:
                media_type = str(row["media_type"])
                status = str(row["indexed_status"])
                bucket = counts.get(media_type)
                if isinstance(bucket, dict) and status in bucket:
                    bucket[status] = int(row["cnt"])
            skipped_with_thumbs = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM media_items
                    WHERE deleted_at IS NULL
                      AND media_type = 'video'
                      AND indexed_status = 'skipped'
                      AND thumbnail_path IS NOT NULL
                      AND thumbnail_path != ''
                    """
                ).fetchone()[0]
            )
        counts["videos_with_thumbnails_skipped"] = skipped_with_thumbs
        return counts

    def list_tag_counts(self) -> list[dict[str, object]]:
        counts: dict[str, int] = {}
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT proton_tags_json FROM media_items WHERE deleted_at IS NULL"
            ).fetchall()
        for row in rows:
            for tag in sorted(set(_parse_tags(row["proton_tags_json"]))):
                counts[tag] = counts.get(tag, 0) + 1
        ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        return [{"tag": tag, "count": count} for tag, count in ordered]

    def mark_indexed(self, media_id: int, *, model_version: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE media_items
                SET indexed_status = 'indexed', indexed_model_version = ?, indexed_error = NULL
                WHERE id = ?
                """,
                (model_version, media_id),
            )

    def mark_skipped(self, media_id: int, *, model_version: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE media_items
                SET indexed_status = 'skipped', indexed_model_version = ?, indexed_error = NULL
                WHERE id = ?
                """,
                (model_version, media_id),
            )

    def mark_failed(self, media_id: int, *, error: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE media_items
                SET indexed_status = 'failed', indexed_error = ?
                WHERE id = ?
                """,
                (error, media_id),
            )

    def list_pending_ocr(self, *, limit: int = 50) -> list[MediaItemRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM media_items
                WHERE deleted_at IS NULL
                  AND media_type = 'photo'
                  AND ocr_status = 'pending'
                  AND thumbnail_path IS NOT NULL
                ORDER BY
                    CASE WHEN proton_tags_json LIKE '%"screenshots"%' THEN 0 ELSE 1 END,
                    captured_at DESC,
                    uid ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [_row_to_media(row) for row in rows]

    def set_ocr_result(self, media_id: int, *, ocr_text: str | None, status: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE media_items SET ocr_text = ?, ocr_status = ? WHERE id = ?",
                (ocr_text, status, media_id),
            )
            conn.execute("DELETE FROM media_ocr_fts WHERE media_id = ?", (media_id,))
            if ocr_text:
                conn.execute(
                    "INSERT INTO media_ocr_fts (media_id, ocr_text) VALUES (?, ?)",
                    (media_id, ocr_text),
                )

    def get_ocr_counts(self) -> dict[str, int]:
        counts = {"pending": 0, "done": 0, "skipped": 0, "failed": 0, "with_text": 0, "total_photos": 0}
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT ocr_status, COUNT(*) AS cnt
                FROM media_items
                WHERE deleted_at IS NULL
                GROUP BY ocr_status
                """
            ).fetchall()
            for row in rows:
                counts[str(row["ocr_status"])] = int(row["cnt"])
            counts["with_text"] = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM media_items
                    WHERE deleted_at IS NULL AND ocr_text IS NOT NULL AND ocr_text != ''
                    """
                ).fetchone()[0]
            )
            counts["total_photos"] = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM media_items
                    WHERE deleted_at IS NULL AND media_type = 'photo'
                    """
                ).fetchone()[0]
            )
        return counts

    def soft_delete(self, uid: str) -> MediaItemRecord | None:
        now = utc_now()
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM media_items WHERE uid = ?", (uid,)).fetchone()
            if row is None:
                return None
            media_id = int(row["id"])
            conn.execute(
                """
                UPDATE media_items
                SET deleted_at = ?, thumbnail_path = NULL
                WHERE id = ?
                """,
                (now, media_id),
            )
            conn.execute("DELETE FROM vec_media_semantic WHERE media_id = ?", (media_id,))
            conn.execute("DELETE FROM vec_media_ocr WHERE media_id = ?", (media_id,))
            conn.execute("DELETE FROM media_ocr_fts WHERE media_id = ?", (media_id,))
            conn.execute("DELETE FROM original_cache WHERE media_id = ?", (media_id,))
            updated = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
            assert updated is not None
            return _row_to_media(updated)
