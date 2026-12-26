"""People, face cluster, and face detection repository."""

from __future__ import annotations

import sqlite3

import numpy as np

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import (
    FaceClusterRecord,
    FaceDetectionRecord,
    PersonAliasRecord,
    PersonRecord,
)
from proton_photo_hub.db.repos.common import pack_vec, unpack_vec, utc_now


def _row_to_alias(row: sqlite3.Row) -> PersonAliasRecord:
    return PersonAliasRecord(
        id=int(row["id"]),
        person_id=int(row["person_id"]),
        alias=str(row["alias"]),
        normalized_alias=str(row["normalized_alias"]),
        created_at=str(row["created_at"]),
    )


def _row_to_person(
    row: sqlite3.Row,
    media_count: int = 0,
    aliases: tuple[PersonAliasRecord, ...] = (),
) -> PersonRecord:
    centroid = unpack_vec(row["centroid_blob"]) if row["centroid_blob"] is not None else None
    return PersonRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        normalized_name=str(row["normalized_name"]),
        centroid=centroid,
        representative_detection_id=row["representative_detection_id"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        media_count=media_count,
        aliases=aliases,
    )


def _row_to_detection(row: sqlite3.Row) -> FaceDetectionRecord:
    return FaceDetectionRecord(
        id=int(row["id"]),
        media_id=int(row["media_id"]),
        cluster_id=row["cluster_id"],
        person_id=row["person_id"],
        bbox=(
            float(row["bbox_x"]),
            float(row["bbox_y"]),
            float(row["bbox_w"]),
            float(row["bbox_h"]),
        ),
        confidence=float(row["confidence"]),
        embedding=unpack_vec(row["embedding_blob"]),
        crop_path=row["crop_path"],
        manual_lock=bool(row["manual_lock"]),
        ignored=bool(row["ignored"]),
        created_at=str(row["created_at"]),
    )


def _row_to_cluster(row: sqlite3.Row, detection_count: int = 0) -> FaceClusterRecord:
    return FaceClusterRecord(
        id=int(row["id"]),
        person_id=row["person_id"],
        representative_detection_id=row["representative_detection_id"],
        ignored=bool(row["ignored"]),
        retired=bool(row["retired"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        detection_count=detection_count,
    )


class PeopleRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_person(
        self,
        name: str,
        *,
        centroid: np.ndarray | None = None,
        representative_detection_id: int | None = None,
    ) -> PersonRecord:
        now = utc_now()
        normalized = name.strip().lower()
        blob = pack_vec(centroid) if centroid is not None else None
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO people (
                    name, normalized_name, centroid_blob, representative_detection_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name.strip(), normalized, blob, representative_detection_id, now, now),
            )
            person_id = int(cursor.lastrowid)
            row = conn.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
            assert row is not None
            return _row_to_person(row, media_count=0)

    def list_aliases_for_person(self, person_id: int) -> list[PersonAliasRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM person_aliases
                WHERE person_id = ?
                ORDER BY normalized_alias ASC, id ASC
                """,
                (person_id,),
            ).fetchall()
            return [_row_to_alias(row) for row in rows]

    def list_all_aliases(self) -> dict[int, list[PersonAliasRecord]]:
        grouped: dict[int, list[PersonAliasRecord]] = {}
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM person_aliases ORDER BY normalized_alias ASC, id ASC"
            ).fetchall()
            for row in rows:
                alias = _row_to_alias(row)
                grouped.setdefault(alias.person_id, []).append(alias)
        return grouped

    def add_person_alias(self, person_id: int, alias: str) -> PersonAliasRecord:
        cleaned = alias.strip()
        if not cleaned:
            raise ValueError("Alias must not be empty")
        normalized = cleaned.lower()
        with self._db.transaction() as conn:
            person_row = conn.execute(
                "SELECT id FROM people WHERE id = ?", (person_id,)
            ).fetchone()
            if person_row is None:
                raise ValueError(f"Person not found: {person_id}")
            name_clash = conn.execute(
                "SELECT id FROM people WHERE normalized_name = ?", (normalized,)
            ).fetchone()
            if name_clash is not None:
                raise ValueError(f"Alias already in use: {cleaned}")
            alias_clash = conn.execute(
                "SELECT id FROM person_aliases WHERE normalized_alias = ?", (normalized,)
            ).fetchone()
            if alias_clash is not None:
                raise ValueError(f"Alias already in use: {cleaned}")
            cursor = conn.execute(
                """
                INSERT INTO person_aliases (person_id, alias, normalized_alias, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (person_id, cleaned, normalized, utc_now()),
            )
            alias_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM person_aliases WHERE id = ?", (alias_id,)
            ).fetchone()
            assert row is not None
            return _row_to_alias(row)

    def delete_person_alias(self, person_id: int, alias_id: int) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM person_aliases WHERE id = ? AND person_id = ?",
                (alias_id, person_id),
            )
            return cursor.rowcount > 0

    def transfer_aliases(self, source_person_id: int, target_person_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE person_aliases SET person_id = ? WHERE person_id = ?",
                (target_person_id, source_person_id),
            )

    def get_person(self, person_id: int) -> PersonRecord | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
            if row is None:
                return None
            count = int(
                conn.execute(
                    """
                    SELECT COUNT(DISTINCT fd.media_id)
                    FROM face_detections fd
                    JOIN media_items m ON m.id = fd.media_id
                    WHERE fd.person_id = ? AND fd.ignored = 0 AND m.deleted_at IS NULL
                    """,
                    (person_id,),
                ).fetchone()[0]
            )
            alias_rows = conn.execute(
                """
                SELECT * FROM person_aliases
                WHERE person_id = ?
                ORDER BY normalized_alias ASC, id ASC
                """,
                (person_id,),
            ).fetchall()
            aliases = tuple(_row_to_alias(a) for a in alias_rows)
            return _row_to_person(row, media_count=count, aliases=aliases)

    def get_person_by_name(self, name: str) -> PersonRecord | None:
        normalized = name.strip().lower()
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM people WHERE normalized_name = ?",
                (normalized,),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    """
                    SELECT p.* FROM people p
                    JOIN person_aliases pa ON pa.person_id = p.id
                    WHERE pa.normalized_alias = ?
                    """,
                    (normalized,),
                ).fetchone()
            if row is None:
                return None
            alias_rows = conn.execute(
                """
                SELECT * FROM person_aliases
                WHERE person_id = ?
                ORDER BY normalized_alias ASC, id ASC
                """,
                (int(row["id"]),),
            ).fetchall()
            return _row_to_person(row, aliases=tuple(_row_to_alias(a) for a in alias_rows))

    def list_people(self) -> list[PersonRecord]:
        aliases_by_person = self.list_all_aliases()
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT p.*, COUNT(DISTINCT CASE
                    WHEN fd.ignored = 0 AND m.deleted_at IS NULL THEN fd.media_id
                END) AS media_count
                FROM people p
                LEFT JOIN face_detections fd ON fd.person_id = p.id
                LEFT JOIN media_items m ON m.id = fd.media_id
                GROUP BY p.id
                ORDER BY media_count DESC, p.normalized_name ASC
                """
            ).fetchall()
            return [
                _row_to_person(
                    row,
                    media_count=int(row["media_count"]),
                    aliases=tuple(aliases_by_person.get(int(row["id"]), [])),
                )
                for row in rows
            ]

    def update_person_centroid(
        self,
        person_id: int,
        centroid: np.ndarray | None,
        *,
        representative_detection_id: int | None = None,
    ) -> None:
        blob = pack_vec(centroid) if centroid is not None else None
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE people
                SET centroid_blob = ?,
                    representative_detection_id = COALESCE(?, representative_detection_id),
                    updated_at = ?
                WHERE id = ?
                """,
                (blob, representative_detection_id, utc_now(), person_id),
            )

    def replace_person_prototypes(
        self, person_id: int, prototypes: list[tuple[np.ndarray, int]]
    ) -> None:
        now = utc_now()
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM person_prototypes WHERE person_id = ?", (person_id,))
            conn.executemany(
                """
                INSERT INTO person_prototypes (
                    person_id, prototype_index, embedding_blob, detection_count, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (person_id, index, pack_vec(embedding), int(count), now)
                    for index, (embedding, count) in enumerate(prototypes)
                ],
            )

    def list_prototypes_for_person(self, person_id: int) -> list[tuple[np.ndarray, int]]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT embedding_blob, detection_count
                FROM person_prototypes
                WHERE person_id = ?
                ORDER BY prototype_index ASC
                """,
                (person_id,),
            ).fetchall()
            return [
                (unpack_vec(row["embedding_blob"]), int(row["detection_count"])) for row in rows
            ]

    def list_all_prototypes(self) -> dict[int, list[np.ndarray]]:
        grouped: dict[int, list[np.ndarray]] = {}
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT person_id, embedding_blob
                FROM person_prototypes
                ORDER BY person_id ASC, prototype_index ASC
                """
            ).fetchall()
            for row in rows:
                grouped.setdefault(int(row["person_id"]), []).append(
                    unpack_vec(row["embedding_blob"])
                )
        return grouped

    def count_prototypes_by_person(self) -> dict[int, int]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT person_id, COUNT(*) AS prototype_count
                FROM person_prototypes
                GROUP BY person_id
                """
            ).fetchall()
            return {int(row["person_id"]): int(row["prototype_count"]) for row in rows}

    def count_unassigned_detections(self) -> int:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM face_detections fd
                JOIN media_items m ON m.id = fd.media_id
                WHERE fd.person_id IS NULL
                  AND fd.manual_lock = 0
                  AND fd.ignored = 0
                  AND m.deleted_at IS NULL
                """
            ).fetchone()
            return int(row["cnt"])

    def retire_clusters_for_person(self, source_person_id: int, target_person_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE face_clusters
                SET person_id = ?, retired = 1, updated_at = ?
                WHERE person_id = ?
                """,
                (target_person_id, utc_now(), source_person_id),
            )

    def delete_person(self, person_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM people WHERE id = ?", (person_id,))

    def create_cluster(
        self,
        *,
        person_id: int | None = None,
        representative_detection_id: int | None = None,
    ) -> FaceClusterRecord:
        now = utc_now()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO face_clusters (
                    person_id, representative_detection_id, ignored, retired, created_at, updated_at
                ) VALUES (?, ?, 0, 0, ?, ?)
                """,
                (person_id, representative_detection_id, now, now),
            )
            cluster_id = int(cursor.lastrowid)
            row = conn.execute("SELECT * FROM face_clusters WHERE id = ?", (cluster_id,)).fetchone()
            assert row is not None
            return _row_to_cluster(row, detection_count=0)

    def get_cluster(self, cluster_id: int) -> FaceClusterRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT fc.*, COUNT(fd.id) AS detection_count
                FROM face_clusters fc
                LEFT JOIN face_detections fd ON fd.cluster_id = fc.id AND fd.ignored = 0
                WHERE fc.id = ?
                GROUP BY fc.id
                """,
                (cluster_id,),
            ).fetchone()
            return _row_to_cluster(row, detection_count=int(row["detection_count"])) if row else None

    def list_unnamed_clusters(self, *, include_ignored: bool = False) -> list[FaceClusterRecord]:
        ignored_clause = "" if include_ignored else "AND fc.ignored = 0"
        det_ignored_clause = "" if include_ignored else "AND fd.ignored = 0"
        sql = f"""
            SELECT fc.*, COUNT(fd.id) AS detection_count
            FROM face_clusters fc
            JOIN face_detections fd
              ON fd.cluster_id = fc.id
             AND fd.person_id IS NULL
             {det_ignored_clause}
            JOIN media_items m
              ON m.id = fd.media_id
             AND m.deleted_at IS NULL
            WHERE fc.person_id IS NULL
              AND fc.retired = 0
              {ignored_clause}
            GROUP BY fc.id
            HAVING COUNT(fd.id) > 0
            ORDER BY detection_count DESC, fc.id ASC
        """
        with self._db.read() as conn:
            rows = conn.execute(sql).fetchall()
            return [_row_to_cluster(row, detection_count=int(row["detection_count"])) for row in rows]

    def retire_empty_unnamed_clusters(self) -> int:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE face_clusters
                SET retired = 1, updated_at = ?
                WHERE person_id IS NULL
                  AND retired = 0
                  AND ignored = 0
                  AND NOT EXISTS (
                      SELECT 1
                      FROM face_detections fd
                      JOIN media_items m ON m.id = fd.media_id
                      WHERE fd.cluster_id = face_clusters.id
                        AND fd.person_id IS NULL
                        AND fd.ignored = 0
                        AND m.deleted_at IS NULL
                  )
                """,
                (utc_now(),),
            )
            return cursor.rowcount

    def set_cluster_person(self, cluster_id: int, person_id: int, *, retired: bool = False) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE face_clusters
                SET person_id = ?, retired = ?, updated_at = ?
                WHERE id = ?
                """,
                (person_id, int(retired), utc_now(), cluster_id),
            )

    def set_cluster_representative(self, cluster_id: int, detection_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE face_clusters
                SET representative_detection_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (detection_id, utc_now(), cluster_id),
            )

    def set_cluster_ignored(self, cluster_id: int, ignored: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE face_clusters SET ignored = ?, updated_at = ? WHERE id = ?",
                (int(ignored), utc_now(), cluster_id),
            )
            conn.execute(
                "UPDATE face_detections SET ignored = ? WHERE cluster_id = ? AND person_id IS NULL",
                (int(ignored), cluster_id),
            )

    def set_cluster_retired(self, cluster_id: int, retired: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE face_clusters SET retired = ?, updated_at = ? WHERE id = ?",
                (int(retired), utc_now(), cluster_id),
            )

    def add_detection(
        self,
        *,
        media_id: int,
        bbox: tuple[float, float, float, float],
        confidence: float,
        embedding: np.ndarray,
        cluster_id: int | None = None,
        person_id: int | None = None,
        crop_path: str | None = None,
        manual_lock: bool = False,
        ignored: bool = False,
    ) -> FaceDetectionRecord:
        now = utc_now()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO face_detections (
                    media_id, cluster_id, person_id, bbox_x, bbox_y, bbox_w, bbox_h,
                    confidence, embedding_blob, crop_path, manual_lock, ignored, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id,
                    cluster_id,
                    person_id,
                    bbox[0],
                    bbox[1],
                    bbox[2],
                    bbox[3],
                    confidence,
                    pack_vec(embedding),
                    crop_path,
                    int(manual_lock),
                    int(ignored),
                    now,
                ),
            )
            detection_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM face_detections WHERE id = ?", (detection_id,)
            ).fetchone()
            assert row is not None
            return _row_to_detection(row)

    def update_detection_features(
        self,
        detection_id: int,
        *,
        bbox: tuple[float, float, float, float],
        confidence: float,
        embedding: np.ndarray,
        crop_path: str | None = None,
    ) -> None:
        """Refresh geometry/embedding while preserving person_id, cluster_id, manual_lock, ignored."""
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE face_detections
                SET bbox_x = ?, bbox_y = ?, bbox_w = ?, bbox_h = ?,
                    confidence = ?, embedding_blob = ?,
                    crop_path = COALESCE(?, crop_path)
                WHERE id = ?
                """,
                (
                    bbox[0],
                    bbox[1],
                    bbox[2],
                    bbox[3],
                    confidence,
                    pack_vec(embedding),
                    crop_path,
                    detection_id,
                ),
            )

    def get_detection(self, detection_id: int) -> FaceDetectionRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM face_detections WHERE id = ?", (detection_id,)
            ).fetchone()
            return _row_to_detection(row) if row is not None else None

    def list_detections_for_media(self, media_id: int) -> list[FaceDetectionRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM face_detections WHERE media_id = ? ORDER BY id ASC",
                (media_id,),
            ).fetchall()
            return [_row_to_detection(row) for row in rows]

    def list_detections_for_cluster(
        self, cluster_id: int, *, unassigned_only: bool = False
    ) -> list[FaceDetectionRecord]:
        """List a cluster's detections.

        ``unassigned_only`` restricts to faces still awaiting a Person (``person_id IS NULL``)
        and not ignored -- the faces an unnamed cluster actually shows and curates. Faces
        assigned elsewhere may keep a stale ``cluster_id`` and must not be swept along.
        """
        clause = "AND person_id IS NULL AND ignored = 0" if unassigned_only else ""
        with self._db.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM face_detections WHERE cluster_id = ? {clause} ORDER BY id ASC",
                (cluster_id,),
            ).fetchall()
            return [_row_to_detection(row) for row in rows]

    def list_detections_for_person(
        self, person_id: int, *, active_only: bool = True
    ) -> list[FaceDetectionRecord]:
        active_clause = "AND m.deleted_at IS NULL" if active_only else ""
        sql = f"""
            SELECT fd.*
            FROM face_detections fd
            JOIN media_items m ON m.id = fd.media_id
            WHERE fd.person_id = ? AND fd.ignored = 0 {active_clause}
            ORDER BY fd.id ASC
        """
        with self._db.read() as conn:
            rows = conn.execute(sql, (person_id,)).fetchall()
            return [_row_to_detection(row) for row in rows]

    def list_unassigned_detections(self) -> list[FaceDetectionRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT fd.*
                FROM face_detections fd
                JOIN media_items m ON m.id = fd.media_id
                WHERE fd.person_id IS NULL
                  AND fd.manual_lock = 0
                  AND fd.ignored = 0
                  AND m.deleted_at IS NULL
                ORDER BY fd.id ASC
                """
            ).fetchall()
            return [_row_to_detection(row) for row in rows]

    def assign_detection_to_person(
        self,
        detection_id: int,
        person_id: int,
        *,
        manual_lock: bool = False,
        cluster_id: int | None = None,
        clear_cluster: bool = False,
    ) -> None:
        self.assign_detections_to_person_batch(
            [detection_id],
            person_id,
            manual_lock=manual_lock,
            cluster_id=cluster_id,
            clear_cluster=clear_cluster,
        )

    def assign_detections_to_person_batch(
        self,
        detection_ids: list[int],
        person_id: int,
        *,
        manual_lock: bool = False,
        cluster_id: int | None = None,
        clear_cluster: bool = False,
    ) -> None:
        """Assign detections to a Person.

        ``cluster_id`` re-parents them onto a cluster; ``clear_cluster`` detaches them from
        their source cluster (manual cherry-picks/reassignments) so later cluster-wide
        curation cannot overwrite them.
        """
        if not detection_ids:
            return
        if cluster_id is not None and clear_cluster:
            raise ValueError("cluster_id and clear_cluster are mutually exclusive")
        with self._db.transaction() as conn:
            if cluster_id is not None or clear_cluster:
                conn.executemany(
                    """
                    UPDATE face_detections
                    SET person_id = ?, manual_lock = ?, cluster_id = ?, ignored = 0
                    WHERE id = ?
                    """,
                    [(person_id, int(manual_lock), cluster_id, det_id) for det_id in detection_ids],
                )
            else:
                conn.executemany(
                    """
                    UPDATE face_detections
                    SET person_id = ?, manual_lock = ?, ignored = 0
                    WHERE id = ?
                    """,
                    [(person_id, int(manual_lock), det_id) for det_id in detection_ids],
                )

    def assign_detections_to_people_batch(
        self,
        assignments: list[tuple[int, int]],
        *,
        manual_lock: bool = False,
    ) -> None:
        if not assignments:
            return
        lock_flag = int(manual_lock)
        where_clause = (
            "WHERE id = ?"
            if manual_lock
            else "WHERE id = ? AND manual_lock = 0 AND ignored = 0 AND person_id IS NULL"
        )
        with self._db.transaction() as conn:
            conn.executemany(
                f"""
                UPDATE face_detections
                SET person_id = ?, manual_lock = ?, ignored = 0, cluster_id = NULL
                {where_clause}
                """,
                [(person_id, lock_flag, det_id) for det_id, person_id in assignments],
            )

    def assign_detection_to_cluster(
        self,
        detection_id: int,
        cluster_id: int,
        *,
        clear_person: bool = False,
        manual_lock: bool | None = None,
    ) -> None:
        self.assign_detections_to_cluster_batch(
            [detection_id],
            cluster_id,
            clear_person=clear_person,
            manual_lock=manual_lock,
        )

    def assign_detections_to_cluster_batch(
        self,
        detection_ids: list[int],
        cluster_id: int,
        *,
        clear_person: bool = False,
        manual_lock: bool | None = None,
    ) -> None:
        if not detection_ids:
            return
        sets = ["cluster_id = ?"]
        base_params: list[object] = [cluster_id]
        if clear_person:
            sets.append("person_id = NULL")
        if manual_lock is not None:
            sets.append("manual_lock = ?")
            base_params.append(int(manual_lock))
        sql = f"UPDATE face_detections SET {', '.join(sets)} WHERE id = ?"
        with self._db.transaction() as conn:
            conn.executemany(sql, [(*base_params, det_id) for det_id in detection_ids])

    def set_detection_crop_path(self, detection_id: int, crop_path: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE face_detections SET crop_path = ? WHERE id = ?",
                (crop_path, detection_id),
            )

    def delete_unlocked_detections_for_media(self, media_id: int) -> None:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id FROM face_detections
                WHERE media_id = ? AND manual_lock = 0 AND ignored = 0
                """,
                (media_id,),
            ).fetchall()
            for row in rows:
                conn.execute("DELETE FROM vec_face_embeddings WHERE detection_id = ?", (row["id"],))
            conn.execute(
                """
                DELETE FROM face_detections
                WHERE media_id = ? AND manual_lock = 0 AND ignored = 0
                """,
                (media_id,),
            )

    def list_cluster_faces(
        self,
        cluster_id: int,
        *,
        person_id: int | None = None,
        limit: int = 120,
        offset: int = 0,
    ) -> tuple[list[dict[str, object]], int]:
        """List a cluster's visible faces (never ignored ones).

        Unnamed clusters (``person_id=None``) only show faces still awaiting a Person;
        named clusters only show faces still assigned to that cluster's Person.
        """
        if person_id is None:
            owner_clause = "AND fd.person_id IS NULL"
            base_params: tuple[object, ...] = (cluster_id,)
        else:
            owner_clause = "AND fd.person_id = ?"
            base_params = (cluster_id, person_id)
        where = f"fd.cluster_id = ? {owner_clause} AND fd.ignored = 0 AND m.deleted_at IS NULL"
        with self._db.read() as conn:
            total = int(
                conn.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM face_detections fd
                    JOIN media_items m ON m.id = fd.media_id
                    WHERE {where}
                    """,
                    base_params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT fd.id AS id, fd.media_id AS media_id, m.uid AS media_uid,
                       m.filename AS filename, m.captured_at AS captured_at,
                       fd.bbox_x AS bbox_x, fd.bbox_y AS bbox_y,
                       fd.bbox_w AS bbox_w, fd.bbox_h AS bbox_h,
                       fd.confidence AS confidence, fd.crop_path AS crop_path
                FROM face_detections fd
                JOIN media_items m ON m.id = fd.media_id
                WHERE {where}
                ORDER BY fd.id ASC
                LIMIT ? OFFSET ?
                """,
                (*base_params, limit, offset),
            ).fetchall()
        faces: list[dict[str, object]] = [
            {
                "id": int(row["id"]),
                "media_id": int(row["media_id"]),
                "media_uid": str(row["media_uid"]),
                "filename": str(row["filename"]),
                "captured_at": str(row["captured_at"]),
                "bbox": (
                    float(row["bbox_x"]),
                    float(row["bbox_y"]),
                    float(row["bbox_w"]),
                    float(row["bbox_h"]),
                ),
                "confidence": float(row["confidence"]),
                "crop_path": row["crop_path"],
            }
            for row in rows
        ]
        return faces, total

    def ignore_detections(self, detection_ids: list[int]) -> int:
        if not detection_ids:
            return 0
        unique_ids = list(dict.fromkeys(detection_ids))
        with self._db.transaction() as conn:
            placeholders = ",".join("?" for _ in unique_ids)
            existing = conn.execute(
                f"SELECT id FROM face_detections WHERE id IN ({placeholders})",
                unique_ids,
            ).fetchall()
            existing_ids = [int(row["id"]) for row in existing]
            if not existing_ids:
                return 0
            conn.executemany(
                """
                UPDATE face_detections
                SET ignored = 1, person_id = NULL, cluster_id = NULL, manual_lock = 1
                WHERE id = ?
                """,
                [(detection_id,) for detection_id in existing_ids],
            )
            return len(existing_ids)

    def delete_detections_for_media(self, media_id: int) -> None:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM face_detections WHERE media_id = ?", (media_id,)
            ).fetchall()
            for row in rows:
                conn.execute("DELETE FROM vec_face_embeddings WHERE detection_id = ?", (row["id"],))
            conn.execute("DELETE FROM face_detections WHERE media_id = ?", (media_id,))
