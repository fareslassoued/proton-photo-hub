"""On-demand H.264 fragmented MP4 streaming via ffmpeg for browser compatibility."""

from __future__ import annotations

import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

_TRANSCODE_SEMAPHORE = threading.BoundedSemaphore(2)


def find_ffmpeg() -> str | None:
    """Return the resolved ``ffmpeg`` executable path, or ``None`` if unavailable."""
    return shutil.which("ffmpeg")


def build_h264_mp4_command(input_path: Path, *, ffmpeg_bin: str) -> list[str]:
    """Build an ffmpeg command that streams upright H.264/AAC fragmented MP4 to stdout."""
    return [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_path.resolve()),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "superfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-profile:v",
        "high",
        "-level:v",
        "4.1",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-movflags",
        "frag_keyframe+empty_moov+default_base_moof",
        "-frag_duration",
        "1000000",
        "-f",
        "mp4",
        "pipe:1",
    ]


def iter_h264_mp4(
    input_path: Path,
    *,
    ffmpeg_bin: str,
    cleanup_input: bool = False,
    semaphore: threading.BoundedSemaphore | None = None,
    chunk_size: int = 64 * 1024,
) -> Iterator[bytes]:
    """Yield fragmented H.264/AAC MP4 bytes from ``ffmpeg``, cleaning up on exit or abort."""
    sem = semaphore or _TRANSCODE_SEMAPHORE
    cmd = build_h264_mp4_command(input_path, ffmpeg_bin=ffmpeg_bin)
    sem.acquire()
    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(chunk_size)
            if not chunk:
                break
            yield chunk
    finally:
        try:
            if proc is not None:
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3.0)
        finally:
            sem.release()
            if cleanup_input:
                input_path.unlink(missing_ok=True)
