"""Re-export barrel for single-writer repositories over SQLite + sqlite-vec."""

from proton_photo_hub.db.repos import (
    GroupingRepository,
    MediaRepository,
    PairingRepository,
    PeopleRepository,
    SyncAndCacheRepository,
    VectorRepository,
)

__all__ = [
    "GroupingRepository",
    "MediaRepository",
    "PairingRepository",
    "PeopleRepository",
    "SyncAndCacheRepository",
    "VectorRepository",
]
