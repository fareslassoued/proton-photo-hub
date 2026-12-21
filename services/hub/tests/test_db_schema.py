from pathlib import Path

from proton_photo_hub.db import Database

EXPECTED_TABLES = {
    "schema_migrations",
    "media_items",
    "people",
    "person_aliases",
    "person_prototypes",
    "face_clusters",
    "face_detections",
    "collections",
    "collection_items",
    "events",
    "event_items",
    "sync_state",
    "original_cache",
    "pairing_pins",
    "paired_devices",
    "vec_media_semantic",
    "vec_face_embeddings",
    "media_ocr_fts",
    "vec_media_ocr",
}


def test_migrate_enables_wal_fk_and_loads_sqlite_vec(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    try:
        db.migrate()

        journal_mode = db.connection.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = db.connection.execute("PRAGMA foreign_keys").fetchone()[0]
        vec_version = db.connection.execute("SELECT vec_version()").fetchone()[0]

        assert journal_mode.lower() == "wal"
        assert foreign_keys == 1
        assert vec_version
    finally:
        db.close()


def test_migrate_creates_all_tables_and_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    try:
        db.migrate()
        db.migrate()

        rows = db.connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
        names = {row[0] for row in rows}
        assert EXPECTED_TABLES.issubset(names)

        media_cols = {
            row[1]
            for row in db.connection.execute("PRAGMA table_info(media_items)").fetchall()
        }
        assert "id" in media_cols
        assert "uid" in media_cols
        assert "deleted_at" in media_cols
        assert "indexed_status" in media_cols

        detection_cols = {
            row[1]
            for row in db.connection.execute("PRAGMA table_info(face_detections)").fetchall()
        }
        assert "id" in detection_cols
        assert "manual_lock" in detection_cols
        assert "ignored" in detection_cols

        sync_cols = {
            row[1]
            for row in db.connection.execute("PRAGMA table_info(sync_state)").fetchall()
        }
        assert "last_full_sync_at" in sync_cols

        applied = db.connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        assert applied == 5

        prototype_cols = {
            row[1]
            for row in db.connection.execute("PRAGMA table_info(person_prototypes)").fetchall()
        }
        assert prototype_cols >= {
            "id",
            "person_id",
            "prototype_index",
            "embedding_blob",
            "detection_count",
            "updated_at",
        }
    finally:
        db.close()


def test_migration_004_backfills_last_full_sync_at_for_completed_sync_rows(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    try:
        with db.transaction() as conn:
            from proton_photo_hub.db.schema import MIGRATIONS, apply_migrations

            # Apply migrations 1-3 to simulate an existing pre-upgrade database.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )
            for version, name, migrate_fn in MIGRATIONS[:3]:
                migrate_fn(conn, 768, 512)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, "2024-01-01T00:00:00+00:00"),
                )
            conn.execute(
                """
                INSERT INTO sync_state (source_key, cursor, last_sync_at, last_error)
                VALUES ('done', NULL, '2024-06-01T10:00:00+00:00', NULL)
                """
            )
            conn.execute(
                """
                INSERT INTO sync_state (source_key, cursor, last_sync_at, last_error)
                VALUES ('in_progress', 'page-2', '2024-06-02T10:00:00+00:00', NULL)
                """
            )
            conn.execute(
                """
                INSERT INTO sync_state (source_key, cursor, last_sync_at, last_error)
                VALUES ('failed_initial', NULL, '2024-06-03T10:00:00+00:00', 'boom')
                """
            )
            conn.execute(
                """
                INSERT INTO sync_state (source_key, cursor, last_sync_at, last_error)
                VALUES ('never', NULL, NULL, NULL)
                """
            )
            apply_migrations(conn, semantic_dim=768, face_dim=512)

        rows = {
            row["source_key"]: row["last_full_sync_at"]
            for row in db.connection.execute("SELECT * FROM sync_state").fetchall()
        }
        assert rows["done"] == "2024-06-01T10:00:00+00:00"
        assert rows["in_progress"] is None
        assert rows["failed_initial"] is None
        assert rows["never"] is None
    finally:
        db.close()
