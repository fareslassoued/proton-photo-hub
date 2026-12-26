"""People, Face Cluster curation, face crops, and direct face tagging routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from proton_photo_hub.api.auth import require_hub_access, require_hub_media_access
from proton_photo_hub.api.context import HubContext, get_hub_context
from proton_photo_hub.api.schemas import (
    AddPersonAliasRequest,
    AssignFacesRequest,
    IgnoreFacesRequest,
    MergeClusterIntoPersonRequest,
    MergePeopleRequest,
    NameClusterRequest,
    SplitFacesRequest,
    TagFaceRequest,
)
from proton_photo_hub.db.models import PersonRecord

router = APIRouter(tags=["people"])

_IMMUTABLE_PRIVATE_CACHE = "private, max-age=604800"


def _serialize_person(
    person: PersonRecord, prototype_count: int = 0
) -> dict[str, object]:
    rep_id = person.representative_detection_id
    return {
        "id": person.id,
        "name": person.name,
        "media_count": person.media_count,
        "representative_detection_id": rep_id,
        "crop_url": f"/api/v1/faces/{rep_id}/crop" if rep_id is not None else None,
        "aliases": [{"id": a.id, "alias": a.alias} for a in person.aliases],
        "prototype_count": prototype_count,
    }


def _serialize_person_with_count(ctx: HubContext, person: PersonRecord) -> dict[str, object]:
    prototype_count = len(ctx.people_repo.list_prototypes_for_person(person.id))
    return _serialize_person(person, prototype_count=prototype_count)


@router.get("/people", dependencies=[Depends(require_hub_access)])
def list_people_and_clusters(
    request: Request,
    include_ignored: bool = Query(default=False),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    prototype_counts = ctx.people_repo.count_prototypes_by_person()
    people = [
        _serialize_person(p, prototype_count=prototype_counts.get(p.id, 0))
        for p in ctx.people_service.list_people()
    ]
    clusters = []
    for cluster in ctx.people_service.list_unnamed_clusters(include_ignored=include_ignored):
        sample_ids = cluster["sample_detection_ids"]
        clusters.append(
            {
                **cluster,
                "sample_crop_urls": [f"/api/v1/faces/{det_id}/crop" for det_id in sample_ids],
            }
        )
    return {"people": people, "unnamed_clusters": clusters}


@router.post("/people/rematch", dependencies=[Depends(require_hub_access)])
def rematch_people(request: Request) -> dict[str, int]:
    ctx = get_hub_context(request)
    return ctx.people_service.rematch_unassigned_faces()


@router.post("/clusters/{cluster_id}/name", dependencies=[Depends(require_hub_access)])
def name_cluster(
    cluster_id: int, payload: NameClusterRequest, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    person = ctx.people_service.name_cluster(cluster_id, payload.name)
    return _serialize_person_with_count(ctx, person)


@router.post("/clusters/{cluster_id}/merge-into-person", dependencies=[Depends(require_hub_access)])
def merge_cluster_into_person(
    cluster_id: int, payload: MergeClusterIntoPersonRequest, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        person = ctx.people_service.merge_cluster_into_person(cluster_id, payload.person_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _serialize_person_with_count(ctx, person)


@router.post("/clusters/{cluster_id}/ignore", dependencies=[Depends(require_hub_access)])
def ignore_cluster(cluster_id: int, request: Request) -> dict[str, object]:
    get_hub_context(request).people_service.ignore_cluster(cluster_id, True)
    return {"cluster_id": cluster_id, "ignored": True}


@router.post("/people/{person_id}/merge", dependencies=[Depends(require_hub_access)])
def merge_people(
    person_id: int, payload: MergePeopleRequest, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        merged = ctx.people_service.merge_people(person_id, payload.target_person_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _serialize_person_with_count(ctx, merged)


@router.post("/people/{person_id}/aliases", dependencies=[Depends(require_hub_access)])
def add_person_alias(
    person_id: int, payload: AddPersonAliasRequest, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        updated = ctx.people_service.add_alias(person_id, payload.alias)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg) from exc
        if "already in use" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg) from exc
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg) from exc
    return _serialize_person_with_count(ctx, updated)


@router.delete("/people/{person_id}/aliases/{alias_id}", dependencies=[Depends(require_hub_access)])
def delete_person_alias(
    person_id: int, alias_id: int, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        updated = ctx.people_service.remove_alias(person_id, alias_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _serialize_person_with_count(ctx, updated)


@router.post("/faces/split", dependencies=[Depends(require_hub_access)])
def split_faces(payload: SplitFacesRequest, request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        cluster = ctx.people_service.split_detections(payload.detection_ids)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "cluster_id": cluster.id,
        "detection_count": cluster.detection_count,
    }


@router.get("/clusters/{cluster_id}/faces", dependencies=[Depends(require_hub_access)])
def list_cluster_faces(
    cluster_id: int,
    request: Request,
    limit: int = Query(default=120, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        return ctx.people_service.list_cluster_faces(
            cluster_id, limit=limit, offset=offset
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/faces/assign", dependencies=[Depends(require_hub_access)])
def assign_faces(payload: AssignFacesRequest, request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        person = ctx.people_service.assign_detections(
            payload.detection_ids,
            person_id=payload.person_id,
            person_name=payload.person_name,
        )
    except ValueError as exc:
        message = str(exc)
        if "not found" in message.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message) from exc
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message) from exc
    return _serialize_person_with_count(ctx, person)


@router.post("/faces/ignore", dependencies=[Depends(require_hub_access)])
def ignore_faces(payload: IgnoreFacesRequest, request: Request) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        ignored_count = ctx.people_service.ignore_detections(payload.detection_ids)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"ignored_count": ignored_count}


@router.post("/faces/{detection_id}/tag", dependencies=[Depends(require_hub_access)])
def tag_face(
    detection_id: int, payload: TagFaceRequest, request: Request
) -> dict[str, object]:
    ctx = get_hub_context(request)
    try:
        person = ctx.people_service.tag_detection(
            detection_id,
            person_id=payload.person_id,
            person_name=payload.person_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_person_with_count(ctx, person)


@router.get("/faces/{detection_id}/crop", dependencies=[Depends(require_hub_media_access)])
def get_face_crop(detection_id: int, request: Request) -> FileResponse:
    crop_path = get_hub_context(request).people_service.get_or_create_crop(detection_id)
    if crop_path is None or not crop_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Face crop not found")
    return FileResponse(
        crop_path,
        media_type="image/webp",
        headers={"Cache-Control": _IMMUTABLE_PRIVATE_CACHE},
    )
