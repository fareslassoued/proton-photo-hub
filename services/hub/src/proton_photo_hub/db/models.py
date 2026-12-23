"""Domain row dataclasses for SQLite repositories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

MediaType = Literal["photo", "video"]
IndexedStatus = Literal["pending", "indexed", "skipped", "failed"]
CollectionKind = Literal["manual", "smart"]


def format_place_label(
    city: str | None, region: str | None, country: str | None
) -> str | None:
    """Format a human-readable Place label from resolved offline components."""
    cleaned_city = (city or "").strip() or None
    cleaned_region = (region or "").strip() or None
    cleaned_country = (country or "").strip() or None
    if (
        cleaned_city
        and cleaned_country
        and cleaned_city.lower() != cleaned_country.lower()
    ):
        return f"{cleaned_city}, {cleaned_country}"
    return cleaned_city or cleaned_region or cleaned_country


@dataclass(frozen=True)
class MediaItemRecord:
    id: int
    uid: str
    media_type: MediaType
    filename: str
    mime_type: str | None
    size_bytes: int | None
    width: int | None
    height: int | None
    captured_at: str
    thumbnail_path: str | None
    thumbnail_variant: str | None
    indexed_status: IndexedStatus
    indexed_model_version: str | None
    indexed_error: str | None
    deleted_at: str | None
    synced_at: str
    duration_seconds: float | None = None
    camera_model: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    proton_tags: tuple[str, ...] = ()
    ocr_text: str | None = None
    ocr_status: str = "pending"
    place_city: str | None = None
    place_region: str | None = None
    place_country: str | None = None
    place_resolved: bool = False
    video_faces_checked: bool = False

    @property
    def place_label(self) -> str | None:
        return format_place_label(self.place_city, self.place_region, self.place_country)


@dataclass(frozen=True)
class SemanticHit:
    media_id: int
    media_uid: str
    score: float


@dataclass(frozen=True)
class PersonAliasRecord:
    id: int
    person_id: int
    alias: str
    normalized_alias: str
    created_at: str


@dataclass(frozen=True)
class PersonRecord:
    id: int
    name: str
    normalized_name: str
    centroid: np.ndarray | None
    representative_detection_id: int | None
    created_at: str
    updated_at: str
    media_count: int = 0
    aliases: tuple[PersonAliasRecord, ...] = ()


@dataclass(frozen=True)
class FaceClusterRecord:
    id: int
    person_id: int | None
    representative_detection_id: int | None
    ignored: bool
    retired: bool
    created_at: str
    updated_at: str
    detection_count: int = 0


@dataclass(frozen=True)
class FaceDetectionRecord:
    id: int
    media_id: int
    cluster_id: int | None
    person_id: int | None
    bbox: tuple[float, float, float, float]
    confidence: float
    embedding: np.ndarray
    crop_path: str | None
    manual_lock: bool
    ignored: bool
    created_at: str


@dataclass(frozen=True)
class CollectionRecord:
    id: int
    name: str
    kind: CollectionKind
    smart_query: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EventRecord:
    id: int
    event_key: str
    title: str
    custom_title: str | None
    start_at: str
    end_at: str
    item_count: int
    cover_media_id: int | None
    updated_at: str
    cover_uid: str | None = None


@dataclass(frozen=True)
class SyncStateRecord:
    source_key: str
    cursor: str | None
    last_sync_at: str | None
    last_error: str | None
    last_full_sync_at: str | None = None


@dataclass(frozen=True)
class OriginalCacheEntry:
    media_id: int
    file_path: str
    size_bytes: int
    last_accessed_at: str
    cached_at: str


@dataclass(frozen=True)
class PairedDeviceRecord:
    id: int
    name: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None
