"""Media timeline listing, detail, thumbnail, and on-demand original streaming routes."""

from __future__ import annotations

import mimetypes
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from proton_photo_hub.api.auth import require_hub_access, require_hub_media_access
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.db.models import MediaItemRecord
from proton_photo_hub.db.repositories import VectorRepository
from proton_photo_hub.sources.proton_sidecar import SidecarRequestError
from proton_photo_hub.sync.transcode import find_ffmpeg, iter_h264_mp4

_IMMUTABLE_PRIVATE_CACHE = "private, max-age=604800"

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


def _build_content_disposition(filename: str, *, download: bool = False) -> str:
    cleaned = filename.replace('"', "_").replace("\\", "_").replace("\r", "").replace("\n", "")
    ascii_name = cleaned.encode("ascii", "ignore").decode("ascii").strip() or "download"
    disposition = "attachment" if download else "inline"
    if cleaned.isascii():
        return f'{disposition}; filename="{ascii_name}"'
    return (
        f'{disposition}; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(cleaned, safe='')}"
    )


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
        "place_city": item.place_city,
        "place_region": item.place_region,
        "place_country": item.place_country,
        "place_label": item.place_label,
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


@router.get("/media/years", dependencies=[Depends(require_hub_access)])
def list_media_years(
    request: Request,
    media_type: str | None = Query(default=None),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    return {"years": ctx.media_repo.list_years(media_type=media_type)}


@router.get("/media/memories", dependencies=[Depends(require_hub_access)])
def list_media_memories(
    request: Request,
    month: int | None = Query(default=None, ge=1, le=12),
    day: int | None = Query(default=None, ge=1, le=31),
    window_days: int = Query(default=0, ge=0, le=3),
    limit: int = Query(default=24, ge=1, le=100),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    today = datetime.now(UTC)
    month = month if month is not None else today.month
    day = day if day is not None else today.day
    items, years = ctx.media_repo.list_memories(
        month=month,
        day=day,
        window_days=window_days,
        limit=limit,
        exclude_year=today.year,
    )
    return {
        "month": month,
        "day": day,
        "items": [serialize_media(item) for item in items],
        "years": years,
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
    return FileResponse(
        thumb_path,
        media_type=_thumbnail_media_type(thumb_path),
        headers={"Cache-Control": _IMMUTABLE_PRIVATE_CACHE},
    )


@router.get("/media/{uid}/similar", dependencies=[Depends(require_hub_access)])
def get_similar_media(
    uid: str,
    request: Request,
    limit: int = Query(default=12, ge=1, le=50),
    min_score: float = Query(default=0.72, ge=0.0, le=1.0),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    item = ctx.media_repo.get_by_uid(uid)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media item not found")
    vec_repo = VectorRepository(ctx.db)
    source_vec = vec_repo.get_media_embeddings([item.id]).get(item.id)
    if source_vec is None:
        return {"source_uid": uid, "items": []}
    hits = vec_repo.search_media_semantic(source_vec, limit=limit + 25)
    matches: list[tuple[float, MediaItemRecord]] = []
    for hit in hits:
        if hit.media_id == item.id or hit.media_uid == uid:
            continue
        if hit.score < min_score:
            continue
        media = ctx.media_repo.get_by_id(hit.media_id)
        if media is None or media.deleted_at is not None:
            continue
        matches.append((float(hit.score), media))
    matches.sort(key=lambda pair: (-pair[0], pair[1].uid))
    return {
        "source_uid": uid,
        "items": [
            {**serialize_media(media), "score": score}
            for score, media in matches[:limit]
        ],
    }


@router.get("/media/{uid}/original", dependencies=[Depends(require_hub_media_access)])
def get_media_original(
    uid: str,
    request: Request,
    download: bool = Query(default=False),
    transcode: Literal["h264"] | None = Query(default=None),
) -> Response:
    ctx = get_hub_context(request)
    item = ctx.media_repo.get_by_uid(uid)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media item not found")
    if transcode == "h264":
        if item.media_type != "video":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Video transcoding is only supported for videos",
            )
        ffmpeg_bin = find_ffmpeg()
        if ffmpeg_bin is None:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Browser-compatible video transcoding requires ffmpeg on the hub host",
            )
        try:
            local_path, is_temp = ctx.cache.ensure_local_file(uid)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except SidecarRequestError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        mp4_name = f"{Path(item.filename).stem}.mp4"
        return StreamingResponse(
            iter_h264_mp4(local_path, ffmpeg_bin=ffmpeg_bin, cleanup_input=is_temp),
            media_type="video/mp4",
            headers={
                "Content-Disposition": _build_content_disposition(mp4_name, download=download),
                "X-Transcode": "h264",
                "Accept-Ranges": "none",
                "Cache-Control": "no-store",
            },
            background=(
                BackgroundTask(local_path.unlink, missing_ok=True) if is_temp else None
            ),
        )
    media_type = item.mime_type or "application/octet-stream"
    disposition = _build_content_disposition(item.filename, download=download)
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
