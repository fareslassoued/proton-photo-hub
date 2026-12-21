"""Automatic time-gap Event listing, refresh, and custom title rename routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from proton_photo_hub.api.auth import require_hub_access
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.api.routes.media import serialize_media
from proton_photo_hub.api.schemas import RenameEventRequest
from proton_photo_hub.db.models import EventRecord

router = APIRouter(tags=["events"])


def _serialize_event(event: EventRecord) -> dict[str, object]:
    return {
        "id": event.id,
        "event_key": event.event_key,
        "title": event.custom_title or event.title,
        "generated_title": event.title,
        "custom_title": event.custom_title,
        "start_at": event.start_at,
        "end_at": event.end_at,
        "item_count": event.item_count,
        "cover_media_id": event.cover_media_id,
        "cover_thumbnail_url": (
            f"/api/v1/media/{event.cover_uid}/thumbnail" if event.cover_uid else None
        ),
    }


@router.get("/events", dependencies=[Depends(require_hub_access)])
def list_events(
    request: Request,
    limit: int = Query(default=40, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    year: int | None = Query(default=None, ge=1900, le=2200),
    q: str | None = Query(default=None),
) -> dict[str, object]:
    events, total, years = get_hub_context(request).event_service.list_events_page(
        limit=limit, offset=offset, year=year, query=q
    )
    return {
        "events": [_serialize_event(e) for e in events],
        "total": total,
        "limit": limit,
        "offset": offset,
        "years": years,
    }


@router.post("/events/refresh", dependencies=[Depends(require_hub_access)])
def refresh_events(request: Request) -> dict[str, object]:
    events = get_hub_context(request).event_service.refresh_events()
    return {"events": [_serialize_event(e) for e in events]}


@router.patch("/events/{event_id}", dependencies=[Depends(require_hub_access)])
def rename_event(
    event_id: int, payload: RenameEventRequest, request: Request
) -> dict[str, object]:
    event = get_hub_context(request).event_service.rename_event(event_id, payload.title)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return _serialize_event(event)


@router.get("/events/{event_id}/items", dependencies=[Depends(require_hub_access)])
def list_event_items(event_id: int, request: Request) -> dict[str, object]:
    items = get_hub_context(request).event_service.get_event_items(event_id)
    return {"items": [serialize_media(item) for item in items]}
