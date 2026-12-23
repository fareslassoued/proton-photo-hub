"""Pydantic request and response schemas for ``/api/v1/*``."""

from __future__ import annotations

from pydantic import BaseModel, Field


class NameClusterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class AddPersonAliasRequest(BaseModel):
    alias: str = Field(min_length=1, max_length=120)


class MergeClusterIntoPersonRequest(BaseModel):
    person_id: int


class MergePeopleRequest(BaseModel):
    target_person_id: int


class SplitFacesRequest(BaseModel):
    detection_ids: list[int] = Field(min_length=1)


class TagFaceRequest(BaseModel):
    person_id: int | None = None
    person_name: str | None = None


class AssignFacesRequest(BaseModel):
    detection_ids: list[int] = Field(default_factory=list)
    person_id: int | None = None
    person_name: str | None = None


class IgnoreFacesRequest(BaseModel):
    detection_ids: list[int] = Field(default_factory=list)


class CreateCollectionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: str = Field(pattern="^(manual|smart)$")
    smart_query: str | None = None


class UpdateCollectionRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    smart_query: str | None = None


class CollectionItemRequest(BaseModel):
    media_id: int


class RenameEventRequest(BaseModel):
    title: str = Field(max_length=200)


class ExchangePinRequest(BaseModel):
    pin: str = Field(min_length=6, max_length=6)
    device_name: str = Field(min_length=1, max_length=120)


class CreatePinRequest(BaseModel):
    hub_url: str | None = None
