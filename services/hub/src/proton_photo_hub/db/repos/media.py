"""Media item repository."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import MediaItemRecord, format_place_label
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
        place_city=row["place_city"],
        place_region=row["place_region"],
        place_country=row["place_country"],
        place_resolved=bool(row["place_resolved"]),
        video_faces_checked=bool(row["video_faces_checked"]),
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
        include_video_face_backfill: bool = False,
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
        if include_video_face_backfill:
            status_clause += (
                " OR (media_type = 'video' AND indexed_status = 'indexed' "
                "AND indexed_model_version = ? AND video_faces_checked = 0 "
                "AND thumbnail_path IS NOT NULL AND thumbnail_path != '')"
            )
        status_clause += ")"
        clauses = ["deleted_at IS NULL", status_clause]
        params: list[object] = [model_version]
        if include_video_face_backfill:
            params.append(model_version)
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
            videos_pending_face_scan = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM media_items
                    WHERE deleted_at IS NULL
                      AND media_type = 'video'
                      AND indexed_status = 'indexed'
                      AND video_faces_checked = 0
                      AND thumbnail_path IS NOT NULL
                      AND thumbnail_path != ''
                    """
                ).fetchone()[0]
            )
        counts["videos_with_thumbnails_skipped"] = skipped_with_thumbs
        counts["videos_pending_face_scan"] = videos_pending_face_scan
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

    def mark_video_faces_checked(self, media_id: int, *, checked: bool = True) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE media_items SET video_faces_checked = ? WHERE id = ?",
                (int(checked), media_id),
            )

    def list_pending_places(self, *, limit: int = 2000) -> list[MediaItemRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM media_items
                WHERE deleted_at IS NULL
                  AND latitude IS NOT NULL
                  AND longitude IS NOT NULL
                  AND place_resolved = 0
                ORDER BY captured_at DESC, uid ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [_row_to_media(row) for row in rows]

    def bulk_update_places(
        self,
        updates: list[tuple[int, str | None, str | None, str | None]],
    ) -> int:
        if not updates:
            return 0
        with self._db.transaction() as conn:
            cursor = conn.executemany(
                """
                UPDATE media_items
                SET place_city = ?,
                    place_region = ?,
                    place_country = ?,
                    place_resolved = 1
                WHERE id = ?
                """,
                [(city, region, country, media_id) for media_id, city, region, country in updates],
            )
        return int(cursor.rowcount) if cursor.rowcount >= 0 else len(updates)

    def _place_rows(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT place_city, place_region, place_country
            FROM media_items
            WHERE deleted_at IS NULL
              AND place_resolved = 1
              AND (
                  (place_city IS NOT NULL AND place_city != '')
                  OR (place_region IS NOT NULL AND place_region != '')
                  OR (place_country IS NOT NULL AND place_country != '')
              )
            """
        ).fetchall()

    def get_place_status(self) -> dict[str, int]:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL
                        THEN 1 ELSE 0 END), 0) AS geotagged_total,
                    COALESCE(SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL
                        AND place_resolved = 1 THEN 1 ELSE 0 END), 0) AS resolved,
                    COALESCE(SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL
                        AND place_resolved = 0 THEN 1 ELSE 0 END), 0) AS pending
                FROM media_items
                WHERE deleted_at IS NULL
                """
            ).fetchone()
            label_rows = self._place_rows(conn)
        labels = {
            label
            for label_row in label_rows
            if (
                label := format_place_label(
                    label_row["place_city"],
                    label_row["place_region"],
                    label_row["place_country"],
                )
            )
        }
        return {
            "geotagged_total": int(row["geotagged_total"]),
            "resolved": int(row["resolved"]),
            "pending": int(row["pending"]),
            "distinct_places": len(labels),
        }

    def list_place_counts(self) -> list[dict[str, object]]:
        with self._db.read() as conn:
            rows = self._place_rows(conn)
        counts: dict[tuple[str, str | None, str | None], int] = {}
        for row in rows:
            city = (row["place_city"] or "").strip() or None
            region = (row["place_region"] or "").strip() or None
            country = (row["place_country"] or "").strip() or None
            label = format_place_label(city, region, country)
            if not label:
                continue
            key = (label, city, country)
            counts[key] = counts.get(key, 0) + 1
        ordered = sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0][0], item[0][1] or "", item[0][2] or ""),
        )
        return [
            {"label": label, "city": city, "country": country, "count": count}
            for (label, city, country), count in ordered
        ]

    def list_known_place_names(self) -> list[str]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT place_city AS name FROM media_items
                WHERE deleted_at IS NULL AND place_resolved = 1
                  AND place_city IS NOT NULL AND place_city != ''
                UNION
                SELECT place_region AS name FROM media_items
                WHERE deleted_at IS NULL AND place_resolved = 1
                  AND place_region IS NOT NULL AND place_region != ''
                UNION
                SELECT place_country AS name FROM media_items
                WHERE deleted_at IS NULL AND place_resolved = 1
                  AND place_country IS NOT NULL AND place_country != ''
                """
            ).fetchall()
        names = {str(row["name"]).strip() for row in rows if str(row["name"]).strip()}
        return sorted(names, key=lambda name: (name.lower(), name))

    def list_years(self, *, media_type: str | None = None) -> list[dict[str, int]]:
        clauses = ["deleted_at IS NULL", "captured_at IS NOT NULL"]
        params: list[object] = []
        if media_type is not None:
            clauses.append("media_type = ?")
            params.append(media_type)
        with self._db.read() as conn:
            rows = conn.execute(
                f"""
                SELECT CAST(strftime('%Y', captured_at) AS INTEGER) AS year,
                       COUNT(*) AS count
                FROM media_items
                WHERE {' AND '.join(clauses)}
                GROUP BY year
                HAVING year IS NOT NULL
                ORDER BY year DESC
                """,
                params,
            ).fetchall()
        return [{"year": int(row["year"]), "count": int(row["count"])} for row in rows]

    def list_memories(
        self,
        *,
        month: int,
        day: int,
        window_days: int = 0,
        limit: int = 24,
        exclude_year: int | None = None,
    ) -> tuple[list[MediaItemRecord], list[int]]:
        # Expand the window against both a leap and a non-leap year so that e.g.
        # Mar 1 ± 1 day covers Feb 28 in non-leap years as well as Feb 29.
        anchors: list[date] = []
        for anchor_year in (2000, 2001):
            try:
                anchors.append(date(anchor_year, month, day))
            except ValueError:
                continue
        if not anchors:
            return [], []
        pairs: list[tuple[int, int]] = []
        for anchor in anchors:
            for offset in range(-max(0, window_days), max(0, window_days) + 1):
                candidate = anchor + timedelta(days=offset)
                pair = (candidate.month, candidate.day)
                if pair not in pairs:
                    pairs.append(pair)
        clauses = ["deleted_at IS NULL"]
        params: list[object] = []
        if exclude_year is not None:
            clauses.append("CAST(strftime('%Y', captured_at) AS INTEGER) != ?")
            params.append(exclude_year)
        pair_clause = " OR ".join(
            "(strftime('%m', captured_at) = ? AND strftime('%d', captured_at) = ?)"
            for _ in pairs
        )
        clauses.append(f"({pair_clause})")
        for pair_month, pair_day in pairs:
            params.extend([f"{pair_month:02d}", f"{pair_day:02d}"])
        where = " AND ".join(clauses)
        with self._db.read() as conn:
            item_rows = conn.execute(
                f"""
                SELECT * FROM media_items
                WHERE {where}
                ORDER BY captured_at DESC, uid ASC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchall()
            year_rows = conn.execute(
                f"""
                SELECT DISTINCT CAST(strftime('%Y', captured_at) AS INTEGER) AS year
                FROM media_items
                WHERE {where}
                ORDER BY year DESC
                """,
                params,
            ).fetchall()
        years = [int(row["year"]) for row in year_rows if row["year"] is not None]
        return [_row_to_media(row) for row in item_rows], years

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
