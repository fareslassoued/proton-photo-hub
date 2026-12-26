from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from PIL import Image

from proton_photo_hub.api.app import create_app
from proton_photo_hub.api.context import HubContext
from proton_photo_hub.api.routes import media as media_routes
from proton_photo_hub.config import HubSettings


def _make_ctx(tmp_path: Path) -> HubContext:
    photos = tmp_path / "photos"
    photos.mkdir()
    Image.new("RGB", (64, 64), color=(10, 80, 160)).save(photos / "photo.jpg", format="JPEG")
    settings = HubSettings(
        _env_file=None,
        data_dir=tmp_path / "data",
        source_mode="local_folder",
        local_folder_path=photos,
        ml_backend="stub",
    )
    return HubContext.from_settings(settings)


@pytest.mark.asyncio
async def test_transcode_h264_validation_and_streaming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _make_ctx(tmp_path)
    app = create_app(ctx, start_scheduler=False)
    try:
        photo = ctx.media_repo.upsert(
            uid="p-1",
            media_type="photo",
            filename="still.jpg",
            mime_type="image/jpeg",
            captured_at="2025-01-01T00:00:00+00:00",
        )
        video = ctx.media_repo.upsert(
            uid="v-1",
            media_type="video",
            filename="clip.mov",
            mime_type="video/quicktime",
            captured_at="2025-01-02T00:00:00+00:00",
        )
        temp_src = tmp_path / "temp-video.mov"
        temp_src.write_bytes(b"fake-video")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 53000)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            # Invalid transcode param -> 422
            bad_param = await client.get(
                f"/api/v1/media/{video.uid}/original?transcode=invalid"
            )
            assert bad_param.status_code == 422

            # Photo -> 400
            on_photo = await client.get(
                f"/api/v1/media/{photo.uid}/original?transcode=h264"
            )
            assert on_photo.status_code == 400

            # Missing ffmpeg -> 501
            monkeypatch.setattr(media_routes, "find_ffmpeg", lambda: None)
            no_ffmpeg = await client.get(
                f"/api/v1/media/{video.uid}/original?transcode=h264"
            )
            assert no_ffmpeg.status_code == 501

            # Mocked transcode stream -> 200, headers, and temp file unlinked
            monkeypatch.setattr(media_routes, "find_ffmpeg", lambda: "/usr/bin/ffmpeg")
            monkeypatch.setattr(
                ctx.cache,
                "ensure_local_file",
                lambda _uid: (temp_src, True),
            )

            def _fake_iter(
                input_path: Path,
                *,
                ffmpeg_bin: str,
                cleanup_input: bool = False,
            ) -> Iterator[bytes]:
                assert input_path == temp_src
                assert ffmpeg_bin == "/usr/bin/ffmpeg"
                assert cleanup_input is True
                try:
                    yield b"\x00\x00\x00\x18ftypiso5"
                    yield b"streamed-mp4-data"
                finally:
                    if cleanup_input:
                        input_path.unlink(missing_ok=True)

            monkeypatch.setattr(media_routes, "iter_h264_mp4", _fake_iter)
            res = await client.get(f"/api/v1/media/{video.uid}/original?transcode=h264")
            assert res.status_code == 200
            assert res.headers["content-type"] == "video/mp4"
            assert res.headers["x-transcode"] == "h264"
            assert res.headers["accept-ranges"] == "none"
            assert res.headers["cache-control"] == "no-store"
            assert 'filename="clip.mp4"' in res.headers["content-disposition"]
            assert res.content == b"\x00\x00\x00\x18ftypiso5streamed-mp4-data"
            assert not temp_src.exists()
    finally:
        ctx.close()


def _build_synthetic_video(src_video: Path) -> None:
    encoders = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    if "libx265" in encoders:
        codec, pix_fmt, size = "libx265", "yuv444p", "161x121"
    else:
        codec, pix_fmt, size = "mpeg4", "yuv420p", "160x120"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration=0.3:size={size}:rate=10",
            "-c:v",
            codec,
            "-pix_fmt",
            pix_fmt,
            str(src_video),
        ],
        check=True,
    )


def _probe_video_stream(video_path: Path) -> dict[str, object]:
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,width,height",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(probe.stdout)["streams"][0]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
@pytest.mark.asyncio
async def test_transcode_h264_streams_real_mp4_with_even_dimensions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _make_ctx(tmp_path)
    app = create_app(ctx, start_scheduler=False)
    try:
        src_video = tmp_path / "odd.mp4"
        await asyncio.to_thread(_build_synthetic_video, src_video)
        video = ctx.media_repo.upsert(
            uid="real-vid",
            media_type="video",
            filename="odd.mp4",
            mime_type="video/mp4",
            size_bytes=src_video.stat().st_size,
            captured_at="2025-01-03T00:00:00+00:00",
        )
        monkeypatch.setattr(ctx.cache, "ensure_local_file", lambda _uid: (src_video, False))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 53001)),
            base_url="http://127.0.0.1:8787",
        ) as client:
            res = await client.get(f"/api/v1/media/{video.uid}/original?transcode=h264")
            assert res.status_code == 200
            assert res.headers["content-type"] == "video/mp4"
            assert res.headers["x-transcode"] == "h264"
            assert b"ftyp" in res.content[:32]
            out_video = tmp_path / "out.mp4"
            out_video.write_bytes(res.content)

            if shutil.which("ffprobe") is not None:
                stream = await asyncio.to_thread(_probe_video_stream, out_video)
                assert stream["codec_name"] == "h264"
                assert stream["pix_fmt"] == "yuv420p"
                assert int(stream["width"]) % 2 == 0  # type: ignore[arg-type]
                assert int(stream["height"]) % 2 == 0  # type: ignore[arg-type]
    finally:
        ctx.close()
