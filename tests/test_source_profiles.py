from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sample_profiles import SAMPLE_PROFILES

from dwnshelf.config import Config
from dwnshelf.importer import parse_ytdl_sub_yaml
from dwnshelf.main import create_app
from dwnshelf.plugins import PluginContext, build_plugin_registry
from dwnshelf.profiles import SourceProfile, SourceProfiles
from dwnshelf.service import _video_url
from dwnshelf.ytdlp import canonical_extractor


def test_config_profiles_are_optional_and_private(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DWNSHELF_SOURCE_PROFILES", "")
    assert Config.from_env().source_profiles == SourceProfiles()
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({
        "group": {
            "host": "groups.example",
            "media_host": "media.example",
            "extractor_key": "Fixture",
        },
    }))
    monkeypatch.setenv("DWNSHELF_SOURCE_PROFILES", str(path))
    config = Config.from_env()
    context = PluginContext(source_profiles=config.source_profiles)
    registry = build_plugin_registry(context)
    assert len(registry.source_adapters) == 1
    assert registry.direct_source("fixture", "Fixture")
    assert not registry.direct_source("group", "Group")
    assert registry.source_adapters[0].supports("https://groups.example/groups/demo/videos")
    public = json.dumps([config.public_site_config(), registry.collections[0].public_manifest()])
    assert "groups.example" not in public
    assert str(path) not in public


@pytest.mark.parametrize("host", [
    "https://example.com", "127.0.0.1", "localhost", "studio.local", "a.internal",
    "example.com/path", "example.com:8888", "a@example.com", "*", "assets..example",
    "store.example?x=sample", "store.example#sample", "-test.example", "0x7f.0x1",
])
def test_hostnames_are_explicit(host: str) -> None:
    with pytest.raises(ValidationError):
        SourceProfile(host=host)


def test_one_host_cannot_accidentally_route_to_two_adapters() -> None:
    with pytest.raises(ValidationError, match="more than one"):
        SourceProfiles(
            gallery=SourceProfile(host="www.gallery.example", aliases=["gallery.example"]),
            directory=SourceProfile(host="Gallery.Example."),
        )


def test_bad_files_fail_without_showing_private_inputs(tmp_path: Path) -> None:
    path = tmp_path / "profiles.json"
    with pytest.raises(ValueError, match="Cannot read") as problem:
        SourceProfiles.load(str(path))
    assert str(path) not in str(problem.value)
    for value in [
        '{"private-fixture": {}}', '{"group":{"host":"private-fixture@"}}',
        '{"profile": {"host":"test.example","private-fixture":"fixture"}}',
        '{"private-fixture":',
    ]:
        path.write_text(value)
        with pytest.raises(ValueError, match="Invalid") as problem:
            SourceProfiles.load(str(path))
        assert "private-fixture" not in str(problem.value)
    path.write_bytes(b" " * (64 * 1024 + 1))
    with pytest.raises(ValueError, match="64 KiB"):
        SourceProfiles.load(str(path))


def test_pages_and_media_have_separate_trust_boundaries() -> None:
    group = SAMPLE_PROFILES.group
    assert group.matches_url("https://www.groups.example/groups/sample/videos")
    assert group.allows_media("assets.media.example")
    assert not group.allows_media("othermedia.example")
    assert not group.allows_media("media.example.untrusted.example")
    for url in [
        "https://assets.media.example/groups/sample/videos",
        "https://groups.example.invalid/", "https://name@groups.example/",
        "https://groups.example:444/", "file://groups.example/demo",
        "https://groups.example:invalid/", "https://[groups.example/",
    ]:
        assert not group.matches_url(url)


def test_configured_directory_paths_are_respected() -> None:
    profiles = SourceProfiles(directory=SourceProfile(host="studio.example", creator_path="authors"))
    adapter, = build_plugin_registry(PluginContext(source_profiles=profiles)).source_adapters
    assert adapter.supports("https://studio.example/authors/sky/")
    assert not adapter.supports("https://studio.example/creators/sky/")


def test_bare_ids_use_only_the_configured_origin() -> None:
    mapping = SAMPLE_PROFILES.subscriptions
    yaml_text = "Sky:\n  channel_id: channel-demo-01\nAir:\n  playlist_id: list-demo-01\n"
    with pytest.raises(ValueError, match="complete URLs"):
        parse_ytdl_sub_yaml(yaml_text)
    rows = parse_ytdl_sub_yaml(yaml_text, subscriptions=mapping)
    assert [(row.name, row.kind, row.url) for row in rows] == [
        ("Sky", "channel", "https://www.video.example/channel/channel-demo-01"),
        ("Air", "playlist", "https://www.video.example/playlist?list=list-demo-01"),
    ]
    assert _video_url({"id": "sample"}, rows[0].url, mapping) == (
        "https://www.video.example/watch?v=sample"
    )
    assert _video_url({"id": "sample"}, "https://another.example/sky", mapping) is None
    assert _video_url({"id": "x&next=example"}, rows[0].url, mapping) is None
    assert _video_url({"id": "sample"}, rows[0].url, None) is None


def test_preview_and_queue_use_the_same_mapping(config: Config) -> None:
    payload = {"yaml_text": "Sky:\n  channel_id: channel-demo-01\n"}
    with TestClient(create_app(config)) as client:
        preview = client.post("/api/import/ytdl-sub/preview", json=payload)
        assert preview.status_code == 200
        assert preview.json()["candidates"][0]["url"].startswith("https://www.video.example/")
        assert client.post("/api/import/ytdl-sub", json=payload).status_code == 202


def test_metadata_without_a_provider_does_not_guess_one() -> None:
    assert canonical_extractor({}) == "generic"
    assert canonical_extractor({"extractor": [], "ie_key": "Fixture"}) == "fixture"
    assert canonical_extractor({"extractor_key": "ExamplePlaylist"}) == "example"
    assert canonical_extractor({"extractor_key": "Profile"}) == "profile"


@pytest.mark.parametrize(("page", "download", "referer"), [
    ("https://other.example/post", "https://media.example/demo.mp4", None),
    ("https://groups.example/posts/1", "https://other.example/demo.mp4", None),
    ("https://groups.example/posts/1", "https://name@media.example/demo.mp4", None),
    ("https://groups.example/posts/1", "https://media.example:8443/demo.mp4", None),
    ("https://groups.example/posts/1", "https://media.example/demo.mp4", "https://other.example/"),
])
async def test_worker_rechecks_saved_links_before_downloading(
    config, database, monkeypatch, page, download, referer,
) -> None:
    from dwnshelf.service import DwnshelfService

    service = DwnshelfService(config, database)
    creator = database.upsert_creator(name="Fixture", extractor="group")
    video, _ = database.upsert_video(
        extractor="group", media_id="test", source_url=page, creator_id=creator,
        creator_name="Fixture", title="Example",
        raw_metadata={"ie_key": "Group", "download_url": download, "referer": referer},
    )

    async def unexpected(**kwargs):
        pytest.fail("A private profile rejected this URL before network access")

    monkeypatch.setattr(service.ytdlp, "download", unexpected)
    with pytest.raises(ValueError, match="Refresh the source"):
        await service._download("fixture", video)
    assert database.get_video(video)["status"] == "discovered"
