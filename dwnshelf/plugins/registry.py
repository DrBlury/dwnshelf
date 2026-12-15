from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterable
from typing import Any

from .base import (
    PluginContext,
    PluginDefinition,
    SourceAdapter,
    SourceAdapterPlugin,
    SourceCollectionPlugin,
)


class PluginRegistry:
    def __init__(
        self,
        definitions: Iterable[PluginDefinition] = (),
        *,
        disabled_plugins: frozenset[str] = frozenset(),
    ):
        self._adapters: dict[str, SourceAdapterPlugin] = {}
        self._collections: dict[str, SourceCollectionPlugin] = {}
        for definition in definitions:
            if (
                definition.bundle_id in disabled_plugins
                or definition.plugin_id in disabled_plugins
            ):
                continue
            if isinstance(definition, SourceAdapterPlugin):
                if definition.plugin_id in self._adapters:
                    raise ValueError(f"Duplicate adapter plugin: {definition.plugin_id}")
                self._adapters[definition.plugin_id] = definition
            else:
                if definition.plugin_id in self._collections:
                    raise ValueError(f"Duplicate collection plugin: {definition.plugin_id}")
                if any(
                    item.view_id == definition.view_id
                    for item in self._collections.values()
                ):
                    raise ValueError(f"Duplicate plugin view: {definition.view_id}")
                self._collections[definition.plugin_id] = definition

    @property
    def source_adapters(self) -> tuple[SourceAdapter, ...]:
        return tuple(plugin.adapter for plugin in self._adapters.values())

    @property
    def collections(self) -> tuple[SourceCollectionPlugin, ...]:
        return tuple(self._collections.values())

    def public_manifest(self) -> list[dict[str, Any]]:
        return [plugin.public_manifest() for plugin in self.collections]

    def collection(self, plugin_id: str) -> SourceCollectionPlugin | None:
        return self._collections.get(plugin_id)

    @property
    def enabled_collection_ids(self) -> tuple[str, ...]:
        return tuple(self._collections)

    def source_is_enabled(self, plugin_id: str | None) -> bool:
        return not plugin_id or plugin_id in self._collections

    def collection_for_legacy_category(
        self, category: str
    ) -> SourceCollectionPlugin | None:
        return next(
            (
                plugin
                for plugin in self._collections.values()
                if plugin.legacy_category == category
            ),
            None,
        )

    def direct_source(self, extractor: str, extractor_key: str) -> SourceAdapterPlugin | None:
        key = (extractor.casefold(), extractor_key.casefold())
        for plugin in self._adapters.values():
            for item_extractor, item_key in plugin.direct_download_keys:
                if (item_extractor.casefold(), item_key.casefold()) == key:
                    return plugin
        return None


def build_plugin_registry(
    context: PluginContext,
    *,
    disabled_plugins: frozenset[str] = frozenset(),
) -> PluginRegistry:
    """Discover bundled plugins without central imports for individual adapters."""

    from . import bundled

    definitions: list[PluginDefinition] = []
    modules = sorted(pkgutil.iter_modules(bundled.__path__), key=lambda item: item.name)
    for module_info in modules:
        if module_info.name.startswith("_"):
            continue
        module = importlib.import_module(
            f"{bundled.__name__}.{module_info.name}.plugin"
        )
        factory = getattr(module, "plugin_definitions", None)
        if factory is None:
            raise ValueError(f"Bundled plugin {module_info.name} has no plugin_definitions()")
        definitions.extend(factory(context))
    return PluginRegistry(definitions, disabled_plugins=disabled_plugins)
