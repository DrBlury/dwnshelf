"""Plugin contracts and discovery for optional Dwnshelf capabilities."""

from .base import (
    AdaptedSource,
    PluginContext,
    PluginUnavailableError,
    SourceAdapter,
    SourceAdapterError,
    SourceAdapterPlugin,
    SourceCollectionPlugin,
)
from .registry import PluginRegistry, build_plugin_registry

__all__ = [
    "AdaptedSource",
    "PluginContext",
    "PluginRegistry",
    "PluginUnavailableError",
    "SourceAdapter",
    "SourceAdapterError",
    "SourceAdapterPlugin",
    "SourceCollectionPlugin",
    "build_plugin_registry",
]
