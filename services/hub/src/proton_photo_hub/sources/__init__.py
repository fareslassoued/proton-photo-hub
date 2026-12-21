"""MediaSource protocol and implementations (Proton sidecar and local folder)."""

from proton_photo_hub.sources.base import (
    MediaSource,
    SourceMediaItem,
    ThumbnailData,
    TimelinePage,
)
from proton_photo_hub.sources.local_folder import LocalFolderSource
from proton_photo_hub.sources.proton_sidecar import ProtonSidecarSource

__all__ = [
    "LocalFolderSource",
    "MediaSource",
    "ProtonSidecarSource",
    "SourceMediaItem",
    "ThumbnailData",
    "TimelinePage",
]
