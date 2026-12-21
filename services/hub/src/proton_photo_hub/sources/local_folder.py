"""Offline local-folder MediaSource for development and integration testing."""

from __future__ import annotations

import hashlib
import mimetypes
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageDraw

from proton_photo_hub.sources.base import SourceMediaItem, ThumbnailData, TimelinePage

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
EXIF_DATETIME_ORIGINAL = 36867
EXIF_MAKE = 271
EXIF_MODEL = 272
THUMB_MAX_SIZE = (512, 512)


def _uid_for_relpath(rel_path: str) -> str:
    digest = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:24]
    return f"local:{digest}"


def _extract_photo_metadata(path: Path) -> tuple[str, int | None, int | None, str | None]:
    mtime_iso = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
    try:
        with Image.open(path) as img:
            width, height = img.size
            exif = img.getexif()
            raw_make = exif.get(EXIF_MAKE)
            raw_model = exif.get(EXIF_MODEL)
            make = raw_make.strip() if isinstance(raw_make, str) and raw_make.strip() else ""
            model = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else ""
            if make and model and not model.lower().startswith(make.lower()):
                camera_model: str | None = f"{make} {model}"
            else:
                camera_model = model or make or None
            raw_dt = exif.get(EXIF_DATETIME_ORIGINAL)
            if isinstance(raw_dt, str) and raw_dt.strip():
                try:
                    parsed = datetime.strptime(raw_dt.strip(), "%Y:%m:%d %H:%M:%S")
                    return parsed.replace(tzinfo=UTC).isoformat(), width, height, camera_model
                except ValueError:
                    pass
            return mtime_iso, width, height, camera_model
    except (OSError, ValueError):
        return mtime_iso, None, None, None


class LocalFolderSource:
    """Read-only MediaSource backed by a local directory of photos and videos."""

    source_key = "local_folder"

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self._index: dict[str, Path] = {}
        self._refresh_index()

    def _refresh_index(self) -> list[Path]:
        files: list[Path] = []
        mapping: dict[str, Path] = {}
        if self.root_dir.exists():
            for path in sorted(self.root_dir.rglob("*")):
                if not path.is_file():
                    continue
                ext = path.suffix.lower()
                if ext not in PHOTO_EXTENSIONS and ext not in VIDEO_EXTENSIONS:
                    continue
                rel = path.relative_to(self.root_dir).as_posix()
                uid = _uid_for_relpath(rel)
                mapping[uid] = path
                files.append(path)
        self._index = mapping
        return files

    def get_auth_status(self) -> dict[str, object]:
        return {
            "authenticated": True,
            "account_email": None,
            "mode": "local_folder",
        }

    def start_login(self) -> dict[str, object]:
        return {
            "status": "authenticated",
            "login_url": None,
            "message": "Local folder source requires no authentication.",
        }

    def _to_item(self, path: Path) -> SourceMediaItem:
        rel = path.relative_to(self.root_dir).as_posix()
        uid = _uid_for_relpath(rel)
        ext = path.suffix.lower()
        media_type = "video" if ext in VIDEO_EXTENSIONS else "photo"
        mime_type, _ = mimetypes.guess_type(path.name)
        size_bytes = path.stat().st_size
        if media_type == "photo":
            captured_at, width, height, camera_model = _extract_photo_metadata(path)
        else:
            captured_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
            width, height, camera_model = None, None, None
        return SourceMediaItem(
            uid=uid,
            media_type=media_type,
            filename=path.name,
            mime_type=mime_type,
            size_bytes=size_bytes,
            width=width,
            height=height,
            camera_model=camera_model,
            captured_at=captured_at,
        )

    def sync_timeline(self, cursor: str | None, limit: int) -> TimelinePage:
        files = self._refresh_index()
        items_all = [self._to_item(path) for path in files]
        items_all.sort(key=lambda item: (item.captured_at, item.uid), reverse=True)

        offset = int(cursor) if cursor else 0
        slice_items = items_all[offset : offset + limit]
        next_offset = offset + len(slice_items)
        has_more = next_offset < len(items_all)
        return TimelinePage(
            items=slice_items,
            next_cursor=str(next_offset) if has_more else None,
            has_more=has_more,
            all_known_uids=None if has_more else [item.uid for item in items_all],
        )

    def fetch_thumbnail(self, uid: str) -> ThumbnailData | None:
        self._refresh_index()
        path = self._index.get(uid)
        if path is None or not path.exists():
            return None
        ext = path.suffix.lower()
        buf = BytesIO()
        if ext in VIDEO_EXTENSIONS:
            img = Image.new("RGB", (320, 180), color=(32, 36, 48))
            draw = ImageDraw.Draw(img)
            draw.polygon([(140, 60), (140, 120), (195, 90)], fill=(235, 235, 245))
            img.save(buf, format="WEBP", quality=80)
            return ThumbnailData(bytes=buf.getvalue(), content_type="image/webp", variant="type1")

        with Image.open(path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail(THUMB_MAX_SIZE)
            rgb.save(buf, format="WEBP", quality=85)
        return ThumbnailData(bytes=buf.getvalue(), content_type="image/webp", variant="type2")

    def open_original(self, uid: str) -> BinaryIO:
        self._refresh_index()
        path = self._index.get(uid)
        if path is None or not path.exists():
            raise FileNotFoundError(f"Media item not found: {uid}")
        return path.open("rb")
