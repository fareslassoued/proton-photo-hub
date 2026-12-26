"""Versioned SQLite + sqlite-vec schema migrations."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

MigrationFn = Callable[[sqlite3.Connection, int, int], None]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _migration_001_initial(conn: sqlite3.Connection, semantic_dim: int, face_dim: int) -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS media_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT UNIQUE NOT NULL,
            media_type TEXT NOT NULL CHECK (media_type IN ('photo', 'video')),
            filename TEXT NOT NULL,
            mime_type TEXT,
            size_bytes INTEGER,
            width INTEGER,
            height INTEGER,
            captured_at TEXT NOT NULL,
            thumbnail_path TEXT,
            thumbnail_variant TEXT,
            indexed_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (indexed_status IN ('pending', 'indexed', 'failed', 'skipped')),
            indexed_model_version TEXT,
            indexed_error TEXT,
            deleted_at TEXT,
            synced_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_media_items_captured
            ON media_items (captured_at DESC, uid ASC)
        """,
        "CREATE INDEX IF NOT EXISTS idx_media_items_deleted ON media_items (deleted_at)",
        """
        CREATE INDEX IF NOT EXISTS idx_media_items_indexed_status
            ON media_items (indexed_status)
        """,
        """
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            normalized_name TEXT UNIQUE NOT NULL,
            centroid_blob BLOB,
            representative_detection_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS face_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
            representative_detection_id INTEGER,
            ignored INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1)),
            retired INTEGER NOT NULL DEFAULT 0 CHECK (retired IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_face_clusters_person ON face_clusters (person_id)",
        """
        CREATE TABLE IF NOT EXISTS face_detections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            media_id INTEGER NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
            cluster_id INTEGER REFERENCES face_clusters(id) ON DELETE SET NULL,
            person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
            bbox_x REAL NOT NULL,
            bbox_y REAL NOT NULL,
            bbox_w REAL NOT NULL,
            bbox_h REAL NOT NULL,
            confidence REAL NOT NULL,
            embedding_blob BLOB NOT NULL,
            crop_path TEXT,
            manual_lock INTEGER NOT NULL DEFAULT 0 CHECK (manual_lock IN (0, 1)),
            ignored INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1)),
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_face_detections_media ON face_detections (media_id)",
        "CREATE INDEX IF NOT EXISTS idx_face_detections_cluster ON face_detections (cluster_id)",
        "CREATE INDEX IF NOT EXISTS idx_face_detections_person ON face_detections (person_id)",
        """
        CREATE TABLE IF NOT EXISTS collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('manual', 'smart')),
            smart_query TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS collection_items (
            collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
            media_id INTEGER NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
            added_at TEXT NOT NULL,
            PRIMARY KEY (collection_id, media_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_key TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL,
            custom_title TEXT,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            item_count INTEGER NOT NULL,
            cover_media_id INTEGER REFERENCES media_items(id) ON DELETE SET NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS event_items (
            event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            media_id INTEGER NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
            PRIMARY KEY (event_id, media_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sync_state (
            source_key TEXT PRIMARY KEY,
            cursor TEXT,
            last_sync_at TEXT,
            last_error TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS original_cache (
            media_id INTEGER PRIMARY KEY REFERENCES media_items(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            last_accessed_at TEXT NOT NULL,
            cached_at TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_original_cache_lru
            ON original_cache (last_accessed_at ASC)
        """,
        """
        CREATE TABLE IF NOT EXISTS pairing_pins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pin_hash TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            consumed_at TEXT,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS paired_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL,
            last_used_at TEXT,
            revoked_at TEXT
        )
        """,
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_media_semantic USING vec0(
            media_id INTEGER PRIMARY KEY,
            embedding float[{semantic_dim}] distance_metric=cosine
        )
        """,
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_face_embeddings USING vec0(
            detection_id INTEGER PRIMARY KEY,
            embedding float[{face_dim}] distance_metric=cosine
        )
        """,
    ]
    for statement in statements:
        conn.execute(statement)


def _migration_002_person_aliases(
    conn: sqlite3.Connection, _semantic_dim: int, _face_dim: int
) -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS person_aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
            alias TEXT NOT NULL,
            normalized_alias TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_person_aliases_person ON person_aliases (person_id)",
    ]
    for statement in statements:
        conn.execute(statement)


def _migration_003_rich_metadata_and_ocr(
    conn: sqlite3.Connection, semantic_dim: int, _face_dim: int
) -> None:
    statements = [
        "ALTER TABLE media_items ADD COLUMN duration_seconds REAL",
        "ALTER TABLE media_items ADD COLUMN camera_model TEXT",
        "ALTER TABLE media_items ADD COLUMN latitude REAL",
        "ALTER TABLE media_items ADD COLUMN longitude REAL",
        "ALTER TABLE media_items ADD COLUMN proton_tags_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE media_items ADD COLUMN ocr_text TEXT",
        (
            "ALTER TABLE media_items ADD COLUMN ocr_status TEXT NOT NULL DEFAULT 'pending' "
            "CHECK (ocr_status IN ('pending', 'done', 'skipped', 'failed'))"
        ),
        "UPDATE media_items SET ocr_status = 'skipped' WHERE media_type = 'video'",
        "CREATE INDEX IF NOT EXISTS idx_media_items_ocr_status ON media_items (ocr_status)",
        (
            "CREATE VIRTUAL TABLE IF NOT EXISTS media_ocr_fts USING fts5("
            "media_id UNINDEXED, ocr_text, tokenize='unicode61 remove_diacritics 2')"
        ),
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_media_ocr USING vec0(
            media_id INTEGER PRIMARY KEY,
            embedding float[{semantic_dim}] distance_metric=cosine
        )
        """,
    ]
    for statement in statements:
        conn.execute(statement)


def _migration_004_incremental_sync_reconcile(
    conn: sqlite3.Connection, _semantic_dim: int, _face_dim: int
) -> None:
    statements = [
        "ALTER TABLE sync_state ADD COLUMN last_full_sync_at TEXT",
        (
            "UPDATE sync_state SET last_full_sync_at = last_sync_at "
            "WHERE last_sync_at IS NOT NULL AND cursor IS NULL AND last_error IS NULL"
        ),
    ]
    for statement in statements:
        conn.execute(statement)


def _migration_005_person_prototypes(
    conn: sqlite3.Connection, _semantic_dim: int, _face_dim: int
) -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS person_prototypes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
            prototype_index INTEGER NOT NULL,
            embedding_blob BLOB NOT NULL,
            detection_count INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL,
            UNIQUE(person_id, prototype_index)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_person_prototypes_person
            ON person_prototypes (person_id)
        """,
    ]
    for statement in statements:
        conn.execute(statement)


def _migration_006_places_video_faces_indexes(
    conn: sqlite3.Connection, _semantic_dim: int, _face_dim: int
) -> None:
    statements = [
        "ALTER TABLE media_items ADD COLUMN place_city TEXT",
        "ALTER TABLE media_items ADD COLUMN place_region TEXT",
        "ALTER TABLE media_items ADD COLUMN place_country TEXT",
        (
            "ALTER TABLE media_items ADD COLUMN place_resolved INTEGER NOT NULL DEFAULT 0 "
            "CHECK (place_resolved IN (0, 1))"
        ),
        (
            "ALTER TABLE media_items ADD COLUMN video_faces_checked INTEGER NOT NULL DEFAULT 0 "
            "CHECK (video_faces_checked IN (0, 1))"
        ),
        (
            "CREATE INDEX IF NOT EXISTS idx_media_items_place_resolved "
            "ON media_items (place_resolved, deleted_at)"
        ),
        (
            "CREATE INDEX IF NOT EXISTS idx_media_items_place_lookup "
            "ON media_items (place_city, place_country)"
        ),
        (
            "CREATE INDEX IF NOT EXISTS idx_media_items_type_captured "
            "ON media_items (media_type, deleted_at, captured_at DESC, uid ASC)"
        ),
        (
            "CREATE INDEX IF NOT EXISTS idx_media_items_video_faces "
            "ON media_items (media_type, indexed_status, video_faces_checked)"
        ),
    ]
    for statement in statements:
        conn.execute(statement)


MIGRATIONS: list[tuple[int, str, MigrationFn]] = [
    (1, "initial_schema", _migration_001_initial),
    (2, "person_aliases", _migration_002_person_aliases),
    (3, "rich_metadata_and_ocr", _migration_003_rich_metadata_and_ocr),
    (4, "incremental_sync_reconcile", _migration_004_incremental_sync_reconcile),
    (5, "person_prototypes", _migration_005_person_prototypes),
    (6, "places_video_faces_indexes", _migration_006_places_video_faces_indexes),
]


def apply_migrations(
    conn: sqlite3.Connection,
    *,
    semantic_dim: int = 768,
    face_dim: int = 512,
) -> None:
    """Apply pending schema migrations idempotently inside the caller's transaction."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    for version, name, migrate_fn in MIGRATIONS:
        if version in applied:
            continue
        migrate_fn(conn, semantic_dim, face_dim)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (version, name, _utc_now()),
        )
