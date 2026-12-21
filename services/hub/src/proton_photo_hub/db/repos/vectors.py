"""sqlite-vec semantic and face embedding repository."""

from __future__ import annotations

import numpy as np

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import SemanticHit
from proton_photo_hub.db.repos.common import pack_vec, unpack_vec


class VectorRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert_media_embedding(self, media_id: int, embedding: np.ndarray) -> None:
        blob = pack_vec(embedding)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vec_media_semantic WHERE media_id = ?", (media_id,))
            conn.execute(
                "INSERT INTO vec_media_semantic (media_id, embedding) VALUES (?, ?)",
                (media_id, blob),
            )

    def delete_media_embedding(self, media_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vec_media_semantic WHERE media_id = ?", (media_id,))

    def get_media_embeddings(self, media_ids: list[int]) -> dict[int, np.ndarray]:
        if not media_ids:
            return {}
        placeholders = ",".join("?" for _ in media_ids)
        sql = f"SELECT media_id, embedding FROM vec_media_semantic WHERE media_id IN ({placeholders})"
        with self._db.read() as conn:
            rows = conn.execute(sql, media_ids).fetchall()
            return {int(row["media_id"]): unpack_vec(row["embedding"]) for row in rows}

    def search_media_semantic(self, query_embedding: np.ndarray, *, limit: int) -> list[SemanticHit]:
        if limit <= 0:
            return []
        blob = pack_vec(query_embedding)
        with self._db.read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM vec_media_semantic").fetchone()[0])
            if total == 0:
                return []
            k = min(total, limit)
            rows = conn.execute(
                """
                SELECT v.media_id, m.uid, v.distance
                FROM vec_media_semantic v
                JOIN media_items m ON m.id = v.media_id
                WHERE v.embedding MATCH ? AND k = ? AND m.deleted_at IS NULL
                ORDER BY v.distance ASC
                """,
                (blob, k),
            ).fetchall()
            return [
                SemanticHit(
                    media_id=int(row["media_id"]),
                    media_uid=str(row["uid"]),
                    score=1.0 - float(row["distance"]),
                )
                for row in rows
            ]

    def upsert_face_embedding(self, detection_id: int, embedding: np.ndarray) -> None:
        blob = pack_vec(embedding)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vec_face_embeddings WHERE detection_id = ?", (detection_id,))
            conn.execute(
                "INSERT INTO vec_face_embeddings (detection_id, embedding) VALUES (?, ?)",
                (detection_id, blob),
            )

    def upsert_ocr_embedding(self, media_id: int, embedding: np.ndarray) -> None:
        blob = pack_vec(embedding)
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vec_media_ocr WHERE media_id = ?", (media_id,))
            conn.execute(
                "INSERT INTO vec_media_ocr (media_id, embedding) VALUES (?, ?)",
                (media_id, blob),
            )

    def delete_ocr_embedding(self, media_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM vec_media_ocr WHERE media_id = ?", (media_id,))

    def get_ocr_embeddings(self, media_ids: list[int]) -> dict[int, np.ndarray]:
        if not media_ids:
            return {}
        placeholders = ",".join("?" for _ in media_ids)
        sql = f"SELECT media_id, embedding FROM vec_media_ocr WHERE media_id IN ({placeholders})"
        with self._db.read() as conn:
            rows = conn.execute(sql, media_ids).fetchall()
            return {int(row["media_id"]): unpack_vec(row["embedding"]) for row in rows}

    def search_media_ocr(self, query_embedding: np.ndarray, *, limit: int) -> list[SemanticHit]:
        if limit <= 0:
            return []
        blob = pack_vec(query_embedding)
        with self._db.read() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM vec_media_ocr").fetchone()[0])
            if total == 0:
                return []
            k = min(total, limit)
            rows = conn.execute(
                """
                SELECT v.media_id, m.uid, v.distance
                FROM vec_media_ocr v
                JOIN media_items m ON m.id = v.media_id
                WHERE v.embedding MATCH ? AND k = ? AND m.deleted_at IS NULL
                ORDER BY v.distance ASC
                """,
                (blob, k),
            ).fetchall()
            return [
                SemanticHit(
                    media_id=int(row["media_id"]),
                    media_uid=str(row["uid"]),
                    score=1.0 - float(row["distance"]),
                )
                for row in rows
            ]
