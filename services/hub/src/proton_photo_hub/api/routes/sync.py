"""Health, Proton auth, sync trigger/status, and cache stats routes."""

from __future__ import annotations

from dataclasses import asdict
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from proton_photo_hub.api.auth import require_hub_access, require_loopback_only
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.sources.proton_sidecar import SidecarRequestError

router = APIRouter(tags=["sync"])

_PASSTHROUGH_STATUSES = {400, 401, 403, 404, 502, 503}


def _handle_sidecar_error(exc: SidecarRequestError) -> NoReturn:
    code = exc.status_code if exc.status_code in _PASSTHROUGH_STATUSES else 502
    raise HTTPException(status_code=code, detail=exc.detail) from exc


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/auth/status", dependencies=[Depends(require_hub_access)])
def auth_status(request: Request) -> dict[str, object]:
    try:
        return get_hub_context(request).source.get_auth_status()
    except SidecarRequestError as exc:
        _handle_sidecar_error(exc)


@router.post("/auth/login", dependencies=[Depends(require_loopback_only)])
def auth_login(request: Request) -> dict[str, object]:
    try:
        return get_hub_context(request).source.start_login()
    except SidecarRequestError as exc:
        _handle_sidecar_error(exc)


@router.get("/sync/status", dependencies=[Depends(require_hub_access)])
def sync_status(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    state = ctx.sync_repo.get_sync_state(ctx.source.source_key)
    return {
        "source_key": state.source_key,
        "cursor": state.cursor,
        "last_sync_at": state.last_sync_at,
        "last_full_sync_at": state.last_full_sync_at,
        "last_error": state.last_error,
        "is_running": ctx.sync_engine.is_running,
        "interval_minutes": ctx.settings.sync_interval_minutes,
        "reconcile_interval_hours": ctx.settings.sync_reconcile_interval_hours,
    }


@router.post("/sync/run", dependencies=[Depends(require_loopback_only)])
def sync_run(
    request: Request,
    full: bool = Query(default=False),
) -> dict[str, object]:
    try:
        return get_hub_context(request).run_sync_pipeline(index_limit=500, force_full=full)
    except SidecarRequestError as exc:
        _handle_sidecar_error(exc)


@router.get("/cache/stats", dependencies=[Depends(require_hub_access)])
def cache_stats(request: Request) -> dict[str, int]:
    return get_hub_context(request).cache.stats()


@router.get("/index/status", dependencies=[Depends(require_hub_access)])
def index_status(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    return {
        "model_version": ctx.settings.index_model_version,
        "index_video_thumbnails": ctx.settings.index_video_thumbnails,
        "detect_video_faces": ctx.settings.detect_video_faces,
        "index_batch_size": ctx.settings.index_batch_size,
        "counts": ctx.media_repo.get_index_counts(),
    }


@router.post("/index/run", dependencies=[Depends(require_loopback_only)])
def index_run(
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    batch = ctx.indexer.index_pending_batch(limit=limit)
    return {
        "index": asdict(batch),
        "counts": ctx.media_repo.get_index_counts(),
    }


@router.get("/ocr/status", dependencies=[Depends(require_hub_access)])
def ocr_status(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    return {
        "enabled": ctx.settings.ocr_enabled,
        **ctx.media_repo.get_ocr_counts(),
    }


@router.post("/ocr/run", dependencies=[Depends(require_loopback_only)])
def ocr_run(
    request: Request,
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    result = ctx.indexer.index_pending_ocr_batch(limit=limit)
    return {
        "ocr": asdict(result),
        "status": ctx.media_repo.get_ocr_counts(),
    }
