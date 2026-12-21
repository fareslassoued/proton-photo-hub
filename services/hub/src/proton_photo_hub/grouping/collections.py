"""Manual Collections and dynamically evaluated saved-query Smart Collections."""

from __future__ import annotations

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import CollectionRecord, MediaItemRecord
from proton_photo_hub.db.repositories import GroupingRepository, MediaRepository
from proton_photo_hub.search.engine import HybridSearchEngine


class CollectionService:
    """Manages local virtual groupings without modifying Proton Drive."""

    def __init__(self, *, db: Database, search_engine: HybridSearchEngine) -> None:
        self._group_repo = GroupingRepository(db)
        self._media_repo = MediaRepository(db)
        self._search_engine = search_engine

    def create_collection(
        self, name: str, *, kind: str, smart_query: str | None = None
    ) -> CollectionRecord:
        if kind not in {"manual", "smart"}:
            raise ValueError(f"Invalid collection kind: {kind}")
        if kind == "smart" and not (smart_query and smart_query.strip()):
            raise ValueError("Smart Collections require a non-empty smart_query")
        return self._group_repo.create_collection(name, kind=kind, smart_query=smart_query)

    def list_collections(self) -> list[CollectionRecord]:
        return self._group_repo.list_collections()

    def get_collection(self, collection_id: int) -> CollectionRecord | None:
        return self._group_repo.get_collection(collection_id)

    def update_collection(
        self,
        collection_id: int,
        *,
        name: str | None = None,
        smart_query: str | None = None,
    ) -> CollectionRecord | None:
        return self._group_repo.update_collection(
            collection_id, name=name, smart_query=smart_query
        )

    def delete_collection(self, collection_id: int) -> None:
        self._group_repo.delete_collection(collection_id)

    def add_item(self, collection_id: int, media_id: int) -> None:
        self._group_repo.add_collection_item(collection_id, media_id)

    def remove_item(self, collection_id: int, media_id: int) -> None:
        self._group_repo.remove_collection_item(collection_id, media_id)

    def get_collection_items(
        self, collection_id: int, *, limit: int = 200, offset: int = 0
    ) -> list[MediaItemRecord]:
        collection = self._group_repo.get_collection(collection_id)
        if collection is None:
            return []
        if collection.kind == "smart":
            res = self._search_engine.search(
                collection.smart_query or "",
                limit=limit,
                offset=offset,
            )
            return [hit.item for hit in res.results]
        media_ids = self._group_repo.list_collection_media_ids(collection_id)
        slice_ids = media_ids[offset : offset + limit]
        items: list[MediaItemRecord] = []
        for mid in slice_ids:
            item = self._media_repo.get_by_id(mid)
            if item is not None:
                items.append(item)
        return items
