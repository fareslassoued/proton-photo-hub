"""Shared helpers for SQLite repository modules."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def pack_vec(vector: np.ndarray) -> bytes:
    arr = np.asarray(vector, dtype=np.float32)
    return arr.tobytes()


def unpack_vec(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32).copy()
