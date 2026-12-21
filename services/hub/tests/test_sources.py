from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from proton_photo_hub.sources import LocalFolderSource, ProtonSidecarSource


def _make_jpeg(path: Path, color: tuple[int, int, int], exif_dt: str | None = None) -> bytes:
    img = Image.new("RGB", (64, 48), color=color)
    buf = BytesIO()
    if exif_dt is not None:
        exif = img.getexif()
        exif[36867] = exif_dt  # DateTimeOriginal
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG")
    data = buf.getvalue()
    path.write_bytes(data)
    return data


def test_local_folder_source_pagination_exif_thumbnails_and_originals(tmp_path: Path) -> None:
    jpg_bytes = _make_jpeg(
        tmp_path / "trip.jpg", (20, 120, 220), exif_dt="2024:07:15 14:30:00"
    )
    img2 = Image.new("RGB", (32, 32), color=(200, 40, 40))
    img2.save(tmp_path / "portrait.png", format="PNG")
    (tmp_path / "clip.mp4").write_bytes(b"fake-video-bytes")
    (tmp_path / "notes.txt").write_text("ignore me")

    source = LocalFolderSource(tmp_path)
    page1 = source.sync_timeline(cursor=None, limit=2)
    assert len(page1.items) == 2
    assert page1.has_more is True
    assert page1.all_known_uids is None

    page2 = source.sync_timeline(cursor=page1.next_cursor, limit=2)
    assert len(page2.items) == 1
    assert page2.has_more is False
    assert page2.all_known_uids is not None

    all_items = {item.filename: item for item in page1.items + page2.items}
    assert set(all_items.keys()) == {"trip.jpg", "portrait.png", "clip.mp4"}
    assert all_items["trip.jpg"].media_type == "photo"
    assert all_items["trip.jpg"].captured_at.startswith("2024-07-15T14:30:00")
    assert all_items["clip.mp4"].media_type == "video"

    # Deterministic UID across fresh instances
    source2 = LocalFolderSource(tmp_path)
    uids1 = set(page2.all_known_uids)
    uids2 = set(source2.sync_timeline(cursor=None, limit=10).all_known_uids or [])
    assert uids1 == uids2

    # WebP thumbnail generation (type2 photo, type1 video placeholder)
    photo_thumb = source.fetch_thumbnail(all_items["trip.jpg"].uid)
    assert photo_thumb is not None
    assert photo_thumb.variant == "type2"
    assert photo_thumb.content_type == "image/webp"
    with Image.open(BytesIO(photo_thumb.bytes)) as parsed:
        assert parsed.format == "WEBP"

    video_thumb = source.fetch_thumbnail(all_items["clip.mp4"].uid)
    assert video_thumb is not None
    assert video_thumb.variant == "type1"
    with Image.open(BytesIO(video_thumb.bytes)) as parsed:
        assert parsed.format == "WEBP"

    # Original byte streaming
    with source.open_original(all_items["trip.jpg"].uid) as stream:
        assert stream.read() == jpg_bytes


def test_proton_sidecar_source_sends_secret_and_retries_transient_errors() -> None:
    calls: list[tuple[str, str, str | None]] = []
    attempts = {"sync": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("X-Connector-Secret")))
        if request.url.path == "/auth/status":
            return httpx.Response(
                200, json={"authenticated": True, "account_email": "me@proton.me", "mode": "keyring"}
            )
        if request.url.path == "/auth/login":
            return httpx.Response(
                200, json={"status": "authenticated", "login_url": None, "message": "ok"}
            )
        if request.url.path == "/sync/timeline":
            attempts["sync"] += 1
            if attempts["sync"] == 1:
                return httpx.Response(429, json={"error": "rate_limited"})
            if attempts["sync"] == 2:
                return httpx.Response(503, json={"error": "unavailable"})
            body = json.loads(request.content.decode())
            assert body == {"cursor": "c-0", "limit": 50}
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "uid": "proton-1",
                            "media_type": "photo",
                            "filename": "home.jpg",
                            "mime_type": "image/jpeg",
                            "size_bytes": 42,
                            "width": 100,
                            "height": 100,
                            "captured_at": "2025-01-01T00:00:00+00:00",
                        }
                    ],
                    "next_cursor": None,
                    "has_more": False,
                    "all_known_uids": ["proton-1"],
                },
            )
        if request.url.path == "/media/proton-1/thumbnail":
            return httpx.Response(
                200,
                content=b"webp-data",
                headers={"Content-Type": "image/webp", "X-Thumbnail-Variant": "type2"},
            )
        if request.url.path == "/media/proton-1/original":
            return httpx.Response(
                200,
                content=b"full-res-bytes",
                headers={"Content-Type": "image/jpeg"},
            )
        return httpx.Response(404)

    source = ProtonSidecarSource(
        base_url="http://127.0.0.1:8788",
        secret="shared-secret",
        transport=httpx.MockTransport(handler),
        max_retries=3,
        backoff_seconds=0.0,
    )

    assert source.get_auth_status()["authenticated"] is True
    assert source.start_login()["status"] == "authenticated"

    page = source.sync_timeline(cursor="c-0", limit=50)
    assert attempts["sync"] == 3
    assert [item.uid for item in page.items] == ["proton-1"]
    assert page.all_known_uids == ["proton-1"]

    thumb = source.fetch_thumbnail("proton-1")
    assert thumb is not None
    assert thumb.variant == "type2"
    assert thumb.bytes == b"webp-data"

    with source.open_original("proton-1") as stream:
        assert stream.read() == b"full-res-bytes"

    assert all(secret == "shared-secret" for _, _, secret in calls)
    with pytest.raises(ValueError):
        ProtonSidecarSource(base_url="http://127.0.0.1:8788", secret="")


def test_proton_sidecar_source_streams_original_lazily() -> None:
    pulled = {"chunks": 0, "closed": False}

    class _ChunkedBody(httpx.SyncByteStream):
        def __iter__(self):
            for chunk in (b"aaaa", b"bbbb", b"cccc"):
                pulled["chunks"] += 1
                yield chunk

        def close(self) -> None:
            pulled["closed"] = True

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/media/vid-9/original"
        return httpx.Response(200, stream=_ChunkedBody(), headers={"Content-Type": "video/mp4"})

    source = ProtonSidecarSource(
        base_url="http://127.0.0.1:8788",
        secret="shared-secret",
        transport=httpx.MockTransport(handler),
    )
    stream = source.open_original("vid-9")
    assert stream.read(4) == b"aaaa"
    # Second and third chunks were not eagerly pulled into memory
    assert pulled["chunks"] == 1
    stream.close()
    assert pulled["closed"] is True
    source.close()


def test_proton_sidecar_source_preserves_error_detail_on_401() -> None:
    from proton_photo_hub.sources.proton_sidecar import SidecarRequestError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error": "Proton Drive session is not signed in. Click 'Sign in with Proton' in Settings first.",
                "code": "proton_auth_required",
            },
        )

    source = ProtonSidecarSource(
        base_url="http://127.0.0.1:8788",
        secret="shared-secret",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(SidecarRequestError) as exc_info:
        source.sync_timeline(cursor=None, limit=10)
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "proton_auth_required"
    assert "Sign in with Proton" in exc_info.value.detail
    source.close()
