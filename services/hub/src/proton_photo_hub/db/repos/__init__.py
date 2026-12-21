"""Domain-focused SQLite repository modules."""

from proton_photo_hub.db.repos.grouping import GroupingRepository
from proton_photo_hub.db.repos.media import MediaRepository
from proton_photo_hub.db.repos.pairing import PairingRepository
from proton_photo_hub.db.repos.people import PeopleRepository
from proton_photo_hub.db.repos.sync_cache import SyncAndCacheRepository
from proton_photo_hub.db.repos.vectors import VectorRepository

__all__ = [
    "GroupingRepository",
    "MediaRepository",
    "PairingRepository",
    "PeopleRepository",
    "SyncAndCacheRepository",
    "VectorRepository",
]
