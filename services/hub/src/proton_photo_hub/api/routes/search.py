"""Hybrid Smart Search route."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from proton_photo_hub.api.auth import require_hub_access
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.api.routes.media import serialize_media
from proton_photo_hub.search.engine import SearchFilters

router = APIRouter(tags=["search"])


@router.get("/search/tags", dependencies=[Depends(require_hub_access)])
def list_search_tags(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    return {"tags": ctx.media_repo.list_tag_counts()}


@router.get("/search/places", dependencies=[Depends(require_hub_access)])
def list_search_places(request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    return {"places": ctx.media_repo.list_place_counts()}


@router.get("/search", dependencies=[Depends(require_hub_access)])
def search_media(
    request: Request,
    q: str = Query(default=""),
    person_id: Annotated[list[int], Query()] = [],  # noqa: B006
    tag: Annotated[list[str], Query()] = [],  # noqa: B006
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    media_type: str | None = Query(default=None),
    camera: str | None = Query(default=None),
    place: str | None = Query(default=None),
    has_text: bool = Query(default=False),
    ocr_query: str | None = Query(default=None),
    collection_id: int | None = Query(default=None),
    event_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    res = ctx.search_engine.search(
        q,
        filters=SearchFilters(
            person_ids=person_id,
            tags=tag,
            date_from=date_from,
            date_to=date_to,
            media_type=media_type,
            camera_contains=camera,
            place_contains=place,
            has_text=has_text,
            ocr_query=ocr_query,
            collection_id=collection_id,
            event_id=event_id,
        ),
        limit=limit,
        offset=offset,
    )
    return {
        "results": [
            {**serialize_media(hit.item), "score": hit.score}
            for hit in res.results
        ],
        "total": res.total,
        "limit": res.limit,
        "offset": res.offset,
        "parsed": asdict(res.parsed),
    }
