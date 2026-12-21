"""Media timeline listing, detail, thumbnail, and on-demand original streaming routes."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse

from proton_photo_hub.api.auth import require_hub_access, require_hub_media_access
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.db.models import MediaItemRecord
from proton_photo_hub.sources.proton_sidecar import SidecarRequestError

router = APIRouter(tags=["media"])

_SUFFIX_TO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _thumbnail_media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _SUFFIX_TO_MIME:
        return _SUFFIX_TO_MIME[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "image/webp"


def _build_content_disposition(filename: str) -> str:
    cleaned = filename.replace('"', "_").replace("\\", "_").replace("\r", "").replace("\n", "")
    ascii_name = cleaned.encode("ascii", "ignore").decode("ascii").strip() or "download"
    if cleaned.isascii():
        return f'inline; filename="{ascii_name}"'
    return f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(cleaned, safe='')}"


def serialize_media(item: MediaItemRecord) -> dict[str, Any]:
    return {
        "id": item.id,
        "uid": item.uid,
        "media_type": item.media_type,
        "filename": item.filename,
        "mime_type": item.mime_type,
        "size_bytes": item.size_bytes,
        "width": item.width,
        "height": item.height,
        "duration_seconds": item.duration_seconds,
        "camera_model": item.camera_model,
        "latitude": item.latitude,
        "longitude": item.longitude,
        "proton_tags": list(item.proton_tags),
        "ocr_text": item.ocr_text,
        "ocr_status": item.ocr_status,
        "captured_at": item.captured_at,
        "thumbnail_url": f"/api/v1/media/{item.uid}/thumbnail",
        "original_url": f"/api/v1/media/{item.uid}/original",
        "thumbnail_variant": item.thumbnail_variant,
        "indexed_status": item.indexed_status,
    }


@router.get("/media", dependencies=[Depends(require_hub_access)])
def list_media(
    request: Request,
    media_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    page = ctx.media_repo.list_active(limit=limit, offset=offset, media_type=media_type)
    total = ctx.media_repo.count_active(media_type=media_type)
    return {
        "items": [serialize_media(item) for item in page],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/media/{uid}", dependencies=[Depends(require_hub_access)])
def get_media_detail(uid: str, request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    item = ctx.media_repo.get_by_uid(uid)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media item not found")
    people_map = {p.id: p.name for p in ctx.people_repo.list_people()}
    faces = [
        {
            "id": det.id,
            "bbox": {"x": det.bbox[0], "y": det.bbox[1], "w": det.bbox[2], "h": det.bbox[3]},
            "confidence": det.confidence,
            "person_id": det.person_id,
            "person_name": people_map.get(det.person_id) if det.person_id is not None else None,
            "cluster_id": det.cluster_id,
            "manual_lock": det.manual_lock,
            "ignored": det.ignored,
            "crop_url": f"/api/v1/faces/{det.id}/crop",
        }
        for det in ctx.people_repo.list_detections_for_media(item.id)
    ]
    data = serialize_media(item)
    data["faces"] = faces
    data["original_cached"] = ctx.cache.is_cached(uid)
    return data


@router.get("/media/{uid}/thumbnail", dependencies=[Depends(require_hub_media_access)])
def get_media_thumbnail(uid: str, request: Request) -> FileResponse:
    ctx = get_hub_context(request)
    item = ctx.media_repo.get_by_uid(uid)
    if item is None or item.deleted_at is not None or not item.thumbnail_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail not found")
    thumb_path = Path(item.thumbnail_path)
    if not thumb_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail file missing")
    return FileResponse(thumb_path, media_type=_thumbnail_media_type(thumb_path))


@router.get("/media/{uid}/original", dependencies=[Depends(require_hub_media_access)])
def get_media_original(uid: str, request: Request) -> Response:
    ctx = get_hub_context(request)
    item = ctx.media_repo.get_by_uid(uid)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media item not found")
    media_type = item.mime_type or "application/octet-stream"
    disposition = _build_content_disposition(item.filename)
    cached_path = ctx.cache.get_cached_file_path(uid)
    if cached_path is not None:
        try:
            stat_result = os.stat(cached_path)
        except OSError:
            cached_path = None
        else:
            return FileResponse(
                cached_path,
                media_type=media_type,
                stat_result=stat_result,
                headers={
                    "Content-Disposition": disposition,
                    "X-Cache-Status": "HIT",
                },
            )
    try:
        stream = ctx.cache.open_original(uid)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SidecarRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    def _iter_chunks():
        try:
            while True:
                chunk = stream.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            stream.close()

    return StreamingResponse(
        _iter_chunks(),
        media_type=media_type,
        headers={
            "Content-Disposition": disposition,
            "X-Cache-Status": "MISS",
            "Accept-Ranges": "none",
        },
    )
