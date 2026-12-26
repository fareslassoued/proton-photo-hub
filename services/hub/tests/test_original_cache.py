from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import numpy as np

from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    MediaRepository,
    SyncAndCacheRepository,
    VectorRepository,
)
from proton_photo_hub.sync.cache import OriginalCacheService


class _CountingSource:
    source_key = "fake"

    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.blobs = blobs
        self.fetch_counts: dict[str, int] = {}

    def get_auth_status(self) -> dict[str, object]:
        return {"authenticated": True}

    def start_login(self) -> dict[str, object]:
        return {"status": "authenticated"}

    def sync_timeline(self, cursor: str | None, limit: int):  # pragma: no cover - unused
        raise NotImplementedError

    def fetch_thumbnail(self, uid: str):  # pragma: no cover - unused
        return None

    def open_original(self, uid: str) -> BinaryIO:
        self.fetch_counts[uid] = self.fetch_counts.get(uid, 0) + 1
        return BytesIO(self.blobs[uid])


def test_original_cache_hit_lru_eviction_and_oversized_passthrough(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    sync_repo = SyncAndCacheRepository(db)
    vec_repo = VectorRepository(db)

    thumb_dir = tmp_path / "thumbnails"
    thumb_dir.mkdir()
    for uid, ts in [
        ("m1", "2024-01-01T00:00:00+00:00"),
        ("m2", "2024-01-02T00:00:00+00:00"),
        ("m3", "2024-01-03T00:00:00+00:00"),
        ("big", "2024-01-04T00:00:00+00:00"),
    ]:
        thumb = thumb_dir / f"{uid}.webp"
        thumb.write_bytes(b"thumb")
        item = media_repo.upsert(
            uid=uid,
            media_type="photo",
            filename=f"{uid}.jpg",
            mime_type="image/jpeg",
            size_bytes=450,
            width=100,
            height=100,
            captured_at=ts,
            thumbnail_path=str(thumb),
            thumbnail_variant="type2",
        )
        vec = np.zeros(768, dtype=np.float32)
        vec[0] = 1.0
        vec_repo.upsert_media_embedding(item.id, vec)

    blobs = {
        "m1": b"a" * 450,
        "m2": b"b" * 450,
        "m3": b"c" * 450,
        "big": b"x" * 1500,
    }
    source = _CountingSource(blobs)
    cache = OriginalCacheService(
        db=db,
        source=source,
        cache_dir=tmp_path / "cache" / "originals",
        max_bytes=1000,
    )

    with cache.open_original("m1") as s:
        assert s.read() == blobs["m1"]
    with cache.open_original("m2") as s:
        assert s.read() == blobs["m2"]

    # Cache hit on m1 refreshes its LRU timestamp without re-fetching
    with cache.open_original("m1") as s:
        assert s.read() == blobs["m1"]
    assert source.fetch_counts["m1"] == 1

    # Adding m3 exceeds 1000 bytes -> must evict m2 (LRU), keeping m1 and m3
    with cache.open_original("m3") as s:
        assert s.read() == blobs["m3"]

    m1 = media_repo.get_by_uid("m1")
    m2 = media_repo.get_by_uid("m2")
    m3 = media_repo.get_by_uid("m3")
    assert m1 is not None and m2 is not None and m3 is not None
    assert sync_repo.get_cache_entry(m1.id) is not None
    assert sync_repo.get_cache_entry(m2.id) is None
    assert sync_repo.get_cache_entry(m3.id) is not None
    assert sync_repo.total_cache_bytes() == 900

    # Thumbnails, metadata, and semantic vectors for evicted m2 stay intact
    assert Path(m2.thumbnail_path or "").exists()
    assert m2.id in vec_repo.get_media_embeddings([m2.id])

    # Oversized file streams cleanly without exceeding max_bytes cache cap
    with cache.open_original("big") as s:
        assert s.read() == blobs["big"]
    assert sync_repo.total_cache_bytes() <= 1000
    big = media_repo.get_by_uid("big")
    assert big is not None
    assert sync_repo.get_cache_entry(big.id) is None
    db.close()


def test_get_cached_file_path_touches_lru_and_prunes_stale_missing_file(tmp_path: Path) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    sync_repo = SyncAndCacheRepository(db)
    item = media_repo.upsert(
        uid="m1",
        media_type="photo",
        filename="m1.jpg",
        mime_type="image/jpeg",
        captured_at="2024-01-01T00:00:00+00:00",
    )
    source = _CountingSource({"m1": b"x" * 100})
    cache = OriginalCacheService(
        db=db,
        source=source,
        cache_dir=tmp_path / "cache" / "originals",
        max_bytes=1000,
    )
    assert cache.get_cached_file_path("m1") is None

    with cache.open_original("m1") as stream:
        assert stream.read() == b"x" * 100
    entry_before = sync_repo.get_cache_entry(item.id)
    assert entry_before is not None

    cached_path = cache.get_cached_file_path("m1")
    assert cached_path is not None
    assert cached_path.exists()
    entry_after = sync_repo.get_cache_entry(item.id)
    assert entry_after is not None
    assert entry_after.last_accessed_at > entry_before.last_accessed_at
    assert source.fetch_counts["m1"] == 1

    cached_path.unlink()
    assert cache.get_cached_file_path("m1") is None
    assert sync_repo.get_cache_entry(item.id) is None
    db.close()


def test_original_cache_streams_incrementally_and_cleans_up_early_close(tmp_path: Path) -> None:
    events: list[str] = []

    class _ChunkedStream:
        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = list(chunks)

        def read(self, size: int = -1) -> bytes:
            if not self._chunks:
                return b""
            chunk = self._chunks.pop(0)
            events.append(f"read:{len(chunk)}")
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

        def close(self) -> None:
            events.append("close")

    class _StreamingSource:
        source_key = "fake"

        def get_auth_status(self) -> dict[str, object]:
            return {"authenticated": True}

        def start_login(self) -> dict[str, object]:
            return {"status": "authenticated"}

        def sync_timeline(self, cursor: str | None, limit: int):  # pragma: no cover
            raise NotImplementedError

        def fetch_thumbnail(self, uid: str):  # pragma: no cover
            return None

        def open_original(self, uid: str) -> BinaryIO:
            return _ChunkedStream([b"1234", b"5678", b"9012"])  # type: ignore[return-value]

    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    sync_repo = SyncAndCacheRepository(db)
    item = media_repo.upsert(
        uid="vid-1",
        media_type="video",
        filename="vid.mp4",
        mime_type="video/mp4",
        size_bytes=12,
        captured_at="2024-01-01T00:00:00+00:00",
    )
    cache_dir = tmp_path / "cache" / "originals"
    cache = OriginalCacheService(
        db=db, source=_StreamingSource(), cache_dir=cache_dir, max_bytes=10
    )

    # First read returns before later chunks are pulled from upstream!
    stream = cache.open_original("vid-1")
    first = stream.read(4)
    assert first == b"1234"
    assert events == ["read:4"]

    # Closing early removes temporary file and does NOT cache partial bytes
    stream.close()
    assert sync_repo.get_cache_entry(item.id) is None
    assert list(cache_dir.glob(".tmp-*")) == []

    # Full read of oversized item (12 > 10 bytes) streams cleanly without caching
    with cache.open_original("vid-1") as full_stream:
        parts = [full_stream.read(4), full_stream.read(4), full_stream.read(4), full_stream.read(4)]
    assert b"".join(parts) == b"123456789012"
    assert sync_repo.get_cache_entry(item.id) is None
    assert list(cache_dir.glob(".tmp-*")) == []
    db.close()


def test_ensure_local_file_caches_within_limit_and_marks_oversized_as_temp(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "hub.sqlite")
    db.migrate()
    media_repo = MediaRepository(db)
    sync_repo = SyncAndCacheRepository(db)

    small_item = media_repo.upsert(
        uid="small-vid",
        media_type="video",
        filename="small.mp4",
        mime_type="video/mp4",
        size_bytes=400,
        captured_at="2024-01-01T00:00:00+00:00",
    )
    big_item = media_repo.upsert(
        uid="big-vid",
        media_type="video",
        filename="big.mp4",
        mime_type="video/mp4",
        size_bytes=1200,
        captured_at="2024-01-02T00:00:00+00:00",
    )

    source = _CountingSource(
        {
            "small-vid": b"s" * 400,
            "big-vid": b"b" * 1200,
        }
    )
    cache = OriginalCacheService(
        db=db,
        source=source,
        cache_dir=tmp_path / "cache" / "originals",
        max_bytes=1000,
    )

    # First miss downloads once, commits to cache, and returns is_temp=False.
    small_path, small_is_temp = cache.ensure_local_file("small-vid")
    assert small_is_temp is False
    assert small_path.read_bytes() == b"s" * 400
    assert source.fetch_counts["small-vid"] == 1
    assert sync_repo.get_cache_entry(small_item.id) is not None

    # Subsequent call hits cache without re-fetching from source.
    hit_path, hit_is_temp = cache.ensure_local_file("small-vid")
    assert hit_is_temp is False
    assert hit_path == small_path
    assert source.fetch_counts["small-vid"] == 1

    # Oversized file returns a temp file without entering cache; caller unlinks it.
    big_path, big_is_temp = cache.ensure_local_file("big-vid")
    assert big_is_temp is True
    assert big_path.read_bytes() == b"b" * 1200
    assert sync_repo.get_cache_entry(big_item.id) is None
    assert sync_repo.total_cache_bytes() == 400
    big_path.unlink()
    assert not big_path.exists()
    db.close()
