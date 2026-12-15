"""Compatibility imports for source adapters moved into the plugin package."""

from .plugins.base import AdaptedSource, SourceAdapter, SourceAdapterError
from .plugins.bundled.extended_sources.adapters import (
    DirectorySourceAdapter,
    GallerySourceAdapter,
    GroupLoginRequiredError,
    GroupSourceAdapter,
    ProfileSourceAdapter,
    UploadsSourceAdapter,
)

__all__ = [
    "AdaptedSource",
    "DirectorySourceAdapter",
    "GallerySourceAdapter",
    "GroupLoginRequiredError",
    "GroupSourceAdapter",
    "ProfileSourceAdapter",
    "SourceAdapter",
    "SourceAdapterError",
    "UploadsSourceAdapter",
]
