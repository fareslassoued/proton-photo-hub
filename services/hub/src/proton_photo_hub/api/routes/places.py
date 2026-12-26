"""Offline GPS Places status and loopback-only backfill routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from proton_photo_hub.api.auth import require_hub_access, require_loopback_only
from proton_photo_hub.api.context import get_hub_context

router = APIRouter(tags=["places"])


@router.get("/places/status", dependencies=[Depends(require_hub_access)])
def places_status(request: Request) -> dict[str, object]:
    return get_hub_context(request).media_repo.get_place_status()


@router.post("/places/backfill", dependencies=[Depends(require_loopback_only)])
def places_backfill(
    request: Request,
    limit: int = Query(default=2000, ge=1, le=50000),
) -> dict[str, object]:
    return get_hub_context(request).place_resolver.resolve_pending_places(limit=limit)
