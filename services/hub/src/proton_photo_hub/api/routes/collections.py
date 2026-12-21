"""Manual and dynamic Smart Collections routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from proton_photo_hub.api.auth import require_hub_access
from proton_photo_hub.api.context import get_hub_context
from proton_photo_hub.api.routes.media import serialize_media
from proton_photo_hub.api.schemas import (
    CollectionItemRequest,
    CreateCollectionRequest,
    UpdateCollectionRequest,
)
from proton_photo_hub.db.models import CollectionRecord

router = APIRouter(tags=["collections"])


def _serialize_collection(col: CollectionRecord) -> dict[str, object]:
    return {
        "id": col.id,
        "name": col.name,
        "kind": col.kind,
        "smart_query": col.smart_query,
        "created_at": col.created_at,
        "updated_at": col.updated_at,
    }


@router.get("/collections", dependencies=[Depends(require_hub_access)])
def list_collections(request: Request) -> dict[str, object]:
    cols = get_hub_context(request).collection_service.list_collections()
    return {"collections": [_serialize_collection(c) for c in cols]}


@router.post("/collections", dependencies=[Depends(require_hub_access)])
def create_collection(payload: CreateCollectionRequest, request: Request) -> dict[str, object]:
    try:
        col = get_hub_context(request).collection_service.create_collection(
            payload.name,
            kind=payload.kind,
            smart_query=payload.smart_query,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_collection(col)


@router.patch("/collections/{collection_id}", dependencies=[Depends(require_hub_access)])
def update_collection(
    collection_id: int, payload: UpdateCollectionRequest, request: Request
) -> dict[str, object]:
    col = get_hub_context(request).collection_service.update_collection(
        collection_id,
        name=payload.name,
        smart_query=payload.smart_query,
    )
    if col is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    return _serialize_collection(col)


@router.delete("/collections/{collection_id}", dependencies=[Depends(require_hub_access)])
def delete_collection(collection_id: int, request: Request) -> dict[str, object]:
    get_hub_context(request).collection_service.delete_collection(collection_id)
    return {"deleted": True, "id": collection_id}


@router.get("/collections/{collection_id}/items", dependencies=[Depends(require_hub_access)])
def list_collection_items(
    collection_id: int,
    request: Request,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    if ctx.collection_service.get_collection(collection_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    items = ctx.collection_service.get_collection_items(collection_id, limit=limit, offset=offset)
    return {"items": [serialize_media(item) for item in items]}


@router.post("/collections/{collection_id}/items", dependencies=[Depends(require_hub_access)])
def add_collection_item(
    collection_id: int, payload: CollectionItemRequest, request: Request
) -> dict[str, object]:
    get_hub_context(request).collection_service.add_item(collection_id, payload.media_id)
    return {"collection_id": collection_id, "media_id": payload.media_id}


@router.delete(
    "/collections/{collection_id}/items/{media_id}",
    dependencies=[Depends(require_hub_access)],
)
def remove_collection_item(
    collection_id: int, media_id: int, request: Request
) -> dict[str, object]:
    get_hub_context(request).collection_service.remove_item(collection_id, media_id)
    return {"collection_id": collection_id, "media_id": media_id}
