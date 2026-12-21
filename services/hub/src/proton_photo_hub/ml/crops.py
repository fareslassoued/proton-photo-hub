"""Face crop preview generation from cached photo thumbnails."""

from __future__ import annotations

from pathlib import Path

from PIL import Image


def generate_face_crop(
    thumbnail_path: Path,
    bbox: tuple[float, float, float, float],
    output_path: Path,
    *,
    padding_ratio: float = 0.25,
    size: int = 160,
) -> Path:
    """Crop a padded face region from ``thumbnail_path`` and write a WebP preview."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(thumbnail_path) as img:
        rgb = img.convert("RGB")
        width, height = rgb.size
        bx, by, bw, bh = bbox
        pad_x = bw * padding_ratio
        pad_y = bh * padding_ratio
        left = max(0, int((bx - pad_x) * width))
        top = max(0, int((by - pad_y) * height))
        right = min(width, int((bx + bw + pad_x) * width))
        bottom = min(height, int((by + bh + pad_y) * height))
        if right <= left or bottom <= top:
            crop = rgb
        else:
            crop = rgb.crop((left, top, right, bottom))
        crop.thumbnail((size, size))
        crop.save(output_path, format="WEBP", quality=85)
    return output_path
