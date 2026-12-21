"""Single-writer SQLite connection manager with sqlite-vec extension loading."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlite_vec

from proton_photo_hub.db.schema import apply_migrations


class Database:
    """Thread-safe single-writer wrapper around SQLite (WAL) and ``sqlite-vec``."""

    def __init__(self, db_path: Path, *, semantic_dim: int = 768, face_dim: int = 512) -> None:
        self.db_path = db_path
        self.semantic_dim = semantic_dim
        self.face_dim = face_dim
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._configure()

    def _configure(self) -> None:
        self._conn.enable_load_extension(True)
        try:
            sqlite_vec.load(self._conn)
        finally:
            self._conn.enable_load_extension(False)
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA synchronous = NORMAL")

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    def migrate(self) -> None:
        with self.transaction() as conn:
            apply_migrations(conn, semantic_dim=self.semantic_dim, face_dim=self.face_dim)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
