"""LAN pairing PIN and paired device repository."""

from __future__ import annotations

import sqlite3

from proton_photo_hub.db.connection import Database
from proton_photo_hub.db.models import PairedDeviceRecord
from proton_photo_hub.db.repos.common import utc_now


def _row_to_device(row: sqlite3.Row) -> PairedDeviceRecord:
    return PairedDeviceRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        created_at=str(row["created_at"]),
        last_used_at=row["last_used_at"],
        revoked_at=row["revoked_at"],
    )


class PairingRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create_pin(self, pin_hash: str, *, expires_at: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO pairing_pins (pin_hash, expires_at, consumed_at, created_at)
                VALUES (?, ?, NULL, ?)
                """,
                (pin_hash, expires_at, utc_now()),
            )

    def consume_pin(self, pin_hash: str, *, now_iso: str) -> bool:
        with self._db.transaction() as conn:
            row = conn.execute(
                """
                SELECT id FROM pairing_pins
                WHERE pin_hash = ? AND consumed_at IS NULL AND expires_at >= ?
                ORDER BY id DESC LIMIT 1
                """,
                (pin_hash, now_iso),
            ).fetchone()
            if row is None:
                return False
            cursor = conn.execute(
                "UPDATE pairing_pins SET consumed_at = ? WHERE id = ? AND consumed_at IS NULL",
                (now_iso, int(row["id"])),
            )
            return cursor.rowcount == 1

    def exchange_pin_atomically(
        self,
        pin_hash: str,
        *,
        now_iso: str,
        device_name: str,
        token_hash: str,
    ) -> PairedDeviceRecord | None:
        """Consume a single matching live PIN and create its Paired Device in one transaction."""
        with self._db.transaction() as conn:
            pin_row = conn.execute(
                """
                SELECT id FROM pairing_pins
                WHERE pin_hash = ? AND consumed_at IS NULL AND expires_at >= ?
                ORDER BY id DESC LIMIT 1
                """,
                (pin_hash, now_iso),
            ).fetchone()
            if pin_row is None:
                return None
            updated = conn.execute(
                "UPDATE pairing_pins SET consumed_at = ? WHERE id = ? AND consumed_at IS NULL",
                (now_iso, int(pin_row["id"])),
            )
            if updated.rowcount != 1:
                return None
            now = utc_now()
            cursor = conn.execute(
                """
                INSERT INTO paired_devices (name, token_hash, created_at, last_used_at, revoked_at)
                VALUES (?, ?, ?, NULL, NULL)
                """,
                (device_name.strip(), token_hash, now),
            )
            device_id = int(cursor.lastrowid)
            row = conn.execute(
                """
                SELECT id, name, created_at, last_used_at, revoked_at
                FROM paired_devices WHERE id = ?
                """,
                (device_id,),
            ).fetchone()
            assert row is not None
            return _row_to_device(row)

    def create_device(self, name: str, token_hash: str) -> PairedDeviceRecord:
        now = utc_now()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO paired_devices (name, token_hash, created_at, last_used_at, revoked_at)
                VALUES (?, ?, ?, NULL, NULL)
                """,
                (name.strip(), token_hash, now),
            )
            device_id = int(cursor.lastrowid)
            row = conn.execute(
                """
                SELECT id, name, created_at, last_used_at, revoked_at
                FROM paired_devices WHERE id = ?
                """,
                (device_id,),
            ).fetchone()
            assert row is not None
            return _row_to_device(row)

    def get_active_device_by_token_hash(self, token_hash: str) -> PairedDeviceRecord | None:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT id, name, created_at, last_used_at, revoked_at
                FROM paired_devices
                WHERE token_hash = ? AND revoked_at IS NULL
                """,
                (token_hash,),
            ).fetchone()
            return _row_to_device(row) if row is not None else None

    def touch_device(self, device_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE paired_devices SET last_used_at = ? WHERE id = ?",
                (utc_now(), device_id),
            )

    def list_devices(self) -> list[PairedDeviceRecord]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, name, created_at, last_used_at, revoked_at
                FROM paired_devices
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
            return [_row_to_device(row) for row in rows]

    def revoke_device(self, device_id: int) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE paired_devices
                SET revoked_at = ?
                WHERE id = ? AND revoked_at IS NULL
                """,
                (utc_now(), device_id),
            )
            return cursor.rowcount == 1
