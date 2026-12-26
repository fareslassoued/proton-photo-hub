"""Offline GPS coordinate resolution to Places using a local GeoNames KDTree."""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass

import reverse_geocode

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import format_place_label
from proton_photo_hub.db.repositories import MediaRepository
from proton_photo_hub.grouping.events import EventService

logger = logging.getLogger(__name__)

__all__ = ["OfflinePlaceResolver", "PlaceResult", "format_place_label"]


@dataclass(frozen=True)
class PlaceResult:
    city: str | None
    region: str | None
    country: str | None

    @property
    def place_label(self) -> str | None:
        return format_place_label(self.city, self.region, self.country)


def _normalize_coordinate(
    latitude: float | None, longitude: float | None
) -> tuple[float, float] | None:
    if latitude is None or longitude is None:
        return None
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon):
        return None
    if abs(lat) > 90.0 or abs(lon) > 180.0:
        return None
    if abs(lat) < 1e-4 and abs(lon) < 1e-4:
        return None
    return round(lat, 3), round(lon, 3)


def _clean_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _parse_place_result(raw: object) -> PlaceResult | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        try:
            raw = dict(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
    city = _clean_text(raw.get("city"))
    region = _clean_text(raw.get("state")) or _clean_text(raw.get("region"))
    country = _clean_text(raw.get("country"))
    if city is None and region is None and country is None:
        return None
    return PlaceResult(city=city, region=region, country=country)


class OfflinePlaceResolver:
    """Resolves GPS coordinates to Places fully offline with a rounded-coordinate cache."""

    def __init__(
        self,
        db: Database | None = None,
        *,
        event_service: EventService | None = None,
        event_gap_hours: float = 12.0,
        event_min_items: int = 3,
    ) -> None:
        self._db = db
        self._media_repo = MediaRepository(db) if db is not None else None
        self._event_service = event_service
        self._event_gap_hours = event_gap_hours
        self._event_min_items = event_min_items
        self._cache: dict[tuple[float, float], PlaceResult | None] = {}
        # Shared by the sync scheduler thread and HTTP backfill workers; also guards
        # reverse_geocode's lazily-built, non-thread-safe KDTree singleton.
        self._lock = threading.RLock()

    def _ensure_cached(self, coordinates: list[tuple[float, float]]) -> None:
        with self._lock:
            uncached = [
                coord for coord in dict.fromkeys(coordinates) if coord not in self._cache
            ]
            if not uncached:
                return
            try:
                raw_results = reverse_geocode.search(uncached)
            except (OSError, ValueError, RuntimeError) as exc:  # defensive dataset errors
                logger.warning("Offline reverse geocoding failed (%s); marking unresolved.", exc)
                raw_results = []
            if raw_results is None:
                raw_results = []
            elif not isinstance(raw_results, list):
                raw_results = list(raw_results)
            for index, coord in enumerate(uncached):
                raw = raw_results[index] if index < len(raw_results) else None
                self._cache[coord] = _parse_place_result(raw)

    def resolve_coordinates(
        self, latitude: float | None, longitude: float | None
    ) -> PlaceResult | None:
        coord = _normalize_coordinate(latitude, longitude)
        if coord is None:
            return None
        with self._lock:
            self._ensure_cached([coord])
            return self._cache.get(coord)

    def resolve_many(
        self, coordinates: list[tuple[float | None, float | None]]
    ) -> list[PlaceResult | None]:
        keys = [_normalize_coordinate(lat, lon) for lat, lon in coordinates]
        with self._lock:
            self._ensure_cached([key for key in keys if key is not None])
            return [self._cache.get(key) if key is not None else None for key in keys]

    def resolve_pending_places(
        self, *, limit: int = 2000, refresh_events: bool = True
    ) -> dict[str, object]:
        """Resolve active geotagged rows pending Places and refresh Events when enriched.

        Pass ``refresh_events=False`` when the caller refreshes Events itself right after.
        """
        if self._db is None or self._media_repo is None:
            raise RuntimeError("OfflinePlaceResolver requires a Database for backfill")
        with self._lock:
            return self._resolve_pending_places_locked(
                limit=limit, refresh_events=refresh_events
            )

    def _resolve_pending_places_locked(
        self, *, limit: int, refresh_events: bool
    ) -> dict[str, object]:
        assert self._db is not None and self._media_repo is not None
        pending = self._media_repo.list_pending_places(limit=limit)
        resolved = self.resolve_many([(item.latitude, item.longitude) for item in pending])
        updates: list[tuple[int, str | None, str | None, str | None]] = []
        updated = 0
        for item, place in zip(pending, resolved, strict=True):
            city = place.city if place is not None else None
            region = place.region if place is not None else None
            country = place.country if place is not None else None
            if city or region or country:
                updated += 1
            updates.append((item.id, city, region, country))
        self._media_repo.bulk_update_places(updates)
        events_refreshed = False
        if updated > 0 and refresh_events:
            event_service = self._event_service
            if event_service is None:
                event_service = EventService(
                    db=self._db,
                    gap_hours=self._event_gap_hours,
                    min_items=self._event_min_items,
                )
                self._event_service = event_service
            event_service.refresh_events()
            events_refreshed = True
        return {
            "processed": len(pending),
            "updated": updated,
            "events_refreshed": events_refreshed,
            "status": self._media_repo.get_place_status(),
        }
