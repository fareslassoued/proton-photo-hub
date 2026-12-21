"""Narrow read-only MediaSource protocol decoupling sync from Proton SDK."""

from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Literal, Protocol

MediaType = Literal["photo", "video"]
ThumbnailVariant = Literal["type2", "type1"]


@dataclass(frozen=True)
class SourceMediaItem:
    uid: str
    media_type: MediaType
    filename: str
    mime_type: str | None
    size_bytes: int | None
    width: int | None
    height: int | None
    captured_at: str
    duration_seconds: float | None = None
    camera_model: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class TimelinePage:
    items: list[SourceMediaItem]
    next_cursor: str | None
    has_more: bool
    all_known_uids: list[str] | None = None


@dataclass(frozen=True)
class ThumbnailData:
    bytes: bytes
    content_type: str
    variant: ThumbnailVariant


class MediaSource(Protocol):
    source_key: str

    def get_auth_status(self) -> dict[str, object]: ...

    def start_login(self) -> dict[str, object]: ...

    def sync_timeline(self, cursor: str | None, limit: int) -> TimelinePage: ...

    def fetch_thumbnail(self, uid: str) -> ThumbnailData | None: ...

    def open_original(self, uid: str) -> BinaryIO: ...
