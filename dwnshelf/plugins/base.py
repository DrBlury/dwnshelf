from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..profiles import SourceProfile, SourceProfiles


class SourceAdapterError(RuntimeError):
    """Raised when a source adapter cannot safely inspect a supported URL."""


class PluginUnavailableError(RuntimeError):
    """Raised when queued work belongs to a plugin that is currently disabled."""


@dataclass(slots=True)
class AdaptedSource:
    url: str
    kind: str
    metadata: dict[str, Any]
    entries: list[dict[str, Any]]
    complete: bool = True


class SourceAdapter(Protocol):
    def supports(self, url: str) -> bool: ...

    async def probe(self, url: str, max_entries: int) -> AdaptedSource: ...


@dataclass(frozen=True, slots=True)
class PluginContext:
    """Configuration exposed to bundled plugins without coupling them to Config."""

    cookie_file: Path | None = None
    plugin_cookie_file: Path | None = None
    source_profiles: SourceProfiles = field(default_factory=SourceProfiles)


@dataclass(frozen=True, slots=True)
class SourceAdapterPlugin:
    plugin_id: str
    bundle_id: str
    adapter: SourceAdapter
    direct_profile: SourceProfile | None = None
    direct_download_keys: frozenset[tuple[str, str]] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class SourceCollectionPlugin:
    """A plugin-owned source collection rendered by the generic web shell."""

    plugin_id: str
    bundle_id: str
    view_id: str
    nav_label: str
    title: str
    description: str
    input_label: str
    input_placeholder: str = "https://…"
    empty_title: str = "No sources yet"
    empty_description: str = "Add a source URL to begin."
    icon: str = "folder"
    legacy_category: str | None = None
    legacy_view_ids: tuple[str, ...] = ()
    page_size: int = 24

    def public_manifest(self) -> dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "kind": "source_collection",
            "view_id": self.view_id,
            "nav_label": self.nav_label,
            "title": self.title,
            "description": self.description,
            "input_label": self.input_label,
            "input_placeholder": self.input_placeholder,
            "empty_title": self.empty_title,
            "empty_description": self.empty_description,
            "icon": self.icon,
            "page_size": self.page_size,
        }


PluginDefinition = SourceAdapterPlugin | SourceCollectionPlugin
