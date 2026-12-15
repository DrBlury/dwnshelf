from __future__ import annotations

from ...base import (
    PluginContext,
    PluginDefinition,
    SourceAdapterPlugin,
    SourceCollectionPlugin,
)
from .adapters import (
    DirectorySourceAdapter,
    GallerySourceAdapter,
    GroupSourceAdapter,
    ProfileSourceAdapter,
    UploadsSourceAdapter,
)

BUNDLE_ID = "extended-sources"


def plugin_definitions(context: PluginContext) -> tuple[PluginDefinition, ...]:
    profiles = context.source_profiles
    definitions: list[PluginDefinition] = []
    for plugin_id, profile, factory in (
        ("extended-source-profile-a", profiles.profile, ProfileSourceAdapter),
        ("extended-source-profile-b", profiles.uploads, UploadsSourceAdapter),
        ("extended-source-profile-c", profiles.directory, DirectorySourceAdapter),
        ("extended-source-gallery-a", profiles.gallery, GallerySourceAdapter),
        ("extended-source-gallery-b", profiles.group, GroupSourceAdapter),
    ):
        if profile is None:
            continue
        if factory is GroupSourceAdapter:
            primary = context.plugin_cookie_file or context.cookie_file
            fallback = context.cookie_file
            adapter = GroupSourceAdapter(
                profile=profile,
                cookie_file=primary,
                fallback_cookie_files=(fallback,) if fallback and fallback != primary else (),
            )
        else:
            adapter = factory(profile=profile, cookie_file=context.cookie_file)
        direct = isinstance(adapter, (GallerySourceAdapter, GroupSourceAdapter))
        definitions.append(
            SourceAdapterPlugin(
                plugin_id=plugin_id,
                bundle_id=BUNDLE_ID,
                adapter=adapter,
                direct_profile=profile if direct else None,
                direct_download_keys=(
                    frozenset({(adapter.extractor, adapter.extractor_key)})
                    if direct else frozenset()
                ),
            )
        )
    definitions.append(
        SourceCollectionPlugin(
            plugin_id=BUNDLE_ID,
            bundle_id=BUNDLE_ID,
            view_id="collections",
            nav_label="Source collections",
            title="Source collections",
            description="Keep related collections separate from your regular subscriptions.",
            input_label="Collection or gallery URL",
            empty_title="No collection sources yet",
            empty_description="Add a compatible collection or gallery URL above.",
            icon="folder",
            legacy_category="collection",
        )
    )
    return tuple(definitions)
