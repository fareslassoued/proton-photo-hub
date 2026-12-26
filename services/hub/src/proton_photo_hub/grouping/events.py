"""Automatic time-gap Event grouping preserving user-edited custom titles."""

from __future__ import annotations

from datetime import datetime
from itertools import pairwise

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import EventRecord, MediaItemRecord
from proton_photo_hub.db.repositories import GroupingRepository, MediaRepository


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized)


def _format_event_title(start: datetime, end: datetime, place: str | None = None) -> str:
    if start.date() == end.date():
        date_title = start.strftime("%B %-d, %Y")
    else:
        date_title = f"{start.strftime('%b %-d')} – {end.strftime('%b %-d, %Y')}"
    return f"{place} · {date_title}" if place else date_title


def _dominant_place(items: list[MediaItemRecord]) -> str | None:
    counts: dict[str, int] = {}
    for item in items:
        place = (item.place_city or "").strip() or (item.place_label or "").strip()
        if place:
            counts[place] = counts.get(place, 0) + 1
    if not counts:
        return None
    return min(counts.items(), key=lambda pair: (-pair[1], pair[0].lower(), pair[0]))[0]


class EventService:
    """Groups Media Items into time-bounded Events using a configurable gap and minimum size."""

    def __init__(self, *, db: Database, gap_hours: float = 12.0, min_items: int = 3) -> None:
        self._media_repo = MediaRepository(db)
        self._group_repo = GroupingRepository(db)
        self.gap_hours = gap_hours
        self.min_items = min_items

    def refresh_events(self) -> list[EventRecord]:
        items = self._media_repo.list_active()
        if not items:
            self._group_repo.delete_stale_events(set())
            return []

        chronological = sorted(items, key=lambda item: (_parse_iso(item.captured_at), item.uid))
        gap_seconds = self.gap_hours * 3600.0
        groups: list[list[MediaItemRecord]] = []
        current: list[MediaItemRecord] = [chronological[0]]

        for prev, curr in pairwise(chronological):
            delta = (_parse_iso(curr.captured_at) - _parse_iso(prev.captured_at)).total_seconds()
            if delta > gap_seconds:
                groups.append(current)
                current = [curr]
            else:
                current.append(curr)
        groups.append(current)

        existing_events = self._group_repo.list_events_with_media_ids()
        used_existing_keys: set[str] = set()
        valid_keys: set[str] = set()
        for group in groups:
            if len(group) < self.min_items:
                continue
            start_dt = _parse_iso(group[0].captured_at)
            end_dt = _parse_iso(group[-1].captured_at)
            group_ids = {item.id for item in group}

            # Match existing events by overlapping media_ids so prepending an earlier
            # photo keeps custom_title intact (preferring custom-titled events first).
            best_key: str | None = None
            best_rank: tuple[int, int] = (-1, 0)
            for existing_event, existing_media_ids in existing_events:
                if existing_event.event_key in used_existing_keys:
                    continue
                overlap = len(group_ids & existing_media_ids)
                if overlap <= 0:
                    continue
                rank = (1 if existing_event.custom_title else 0, overlap)
                if rank > best_rank:
                    best_rank = rank
                    best_key = existing_event.event_key

            event_key = best_key or f"evt:{group[0].uid}"
            used_existing_keys.add(event_key)
            valid_keys.add(event_key)
            self._group_repo.upsert_event(
                event_key=event_key,
                title=_format_event_title(start_dt, end_dt, _dominant_place(group)),
                start_at=group[0].captured_at,
                end_at=group[-1].captured_at,
                item_count=len(group),
                cover_media_id=group[0].id,
                media_ids=[item.id for item in group],
            )

        self._group_repo.delete_stale_events(valid_keys)
        return self._group_repo.list_events()

    def list_events(self) -> list[EventRecord]:
        return self._group_repo.list_events()

    def list_events_page(
        self,
        *,
        limit: int = 40,
        offset: int = 0,
        year: int | None = None,
        query: str | None = None,
    ) -> tuple[list[EventRecord], int, list[int]]:
        return self._group_repo.list_events_page(
            limit=limit, offset=offset, year=year, query=query
        )

    def rename_event(self, event_id: int, title: str) -> EventRecord | None:
        cleaned = title.strip()
        return self._group_repo.set_event_custom_title(event_id, cleaned or None)

    def get_event_items(self, event_id: int) -> list[MediaItemRecord]:
        media_ids = self._group_repo.list_event_media_ids(event_id)
        items: list[MediaItemRecord] = []
        for mid in media_ids:
            item = self._media_repo.get_by_id(mid)
            if item is not None:
                items.append(item)
        return items
