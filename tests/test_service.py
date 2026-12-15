from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from dwnshelf.config import Config
from dwnshelf.db import Database, SourceDeletedError
from dwnshelf.service import DwnshelfService
from dwnshelf.source_adapters import GroupSourceAdapter
from dwnshelf.ytdlp import (
    ProbeResult,
    YtDlpClient,
    canonical_extractor,
    media_id,
    thumbnail_url,
    validate_resolved_public_url,
)


def test_url_resolution_rejects_private_dns_answers(monkeypatch) -> None:
    monkeypatch.setattr(
        "dwnshelf.ytdlp.socket.getaddrinfo",
        lambda *_args, **_kwargs: [
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError, match="resolves to a private"):
        validate_resolved_public_url("https://media.example.com/video")


async def test_ytdlp_cancellation_terminates_the_child_process(tmp_path: Path) -> None:
    if os.name != "posix":
        pytest.skip("Process-group cancellation is POSIX-specific")
    pid_path = tmp_path / "child.pid"
    client = YtDlpClient(sys.executable, tmp_path)
    script = (
        "import os,pathlib,sys,time;"
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()));"
        "time.sleep(60)"
    )
    task = asyncio.create_task(client._run(["-c", script, str(pid_path)], timeout=120))
    for _ in range(100):
        if pid_path.is_file():
            break
        await asyncio.sleep(0.01)
    assert pid_path.is_file()
    pid = int(pid_path.read_text())

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_probe_ingest_does_not_block_the_request_event_loop(
    config: Config, database: Database, monkeypatch
) -> None:
    service = DwnshelfService(config, database)
    started = Event()
    release = Event()

    def blocking_ingest(*_args) -> None:
        started.set()
        release.wait(timeout=1)

    monkeypatch.setattr(service, "_ingest_probe_sync", blocking_ingest)
    probe = ProbeResult(url="https://example.com", kind="channel", metadata={}, entries=[])
    ingest = asyncio.create_task(service._ingest_probe("job", probe, False, None))
    assert await asyncio.wait_for(asyncio.to_thread(started.wait, 0.5), timeout=1)

    await asyncio.wait_for(asyncio.sleep(0), timeout=0.1)
    release.set()
    await asyncio.wait_for(ingest, timeout=1)


def test_ytdlp_overlays_adapter_metadata_sidecar(tmp_path: Path) -> None:
    media_path = tmp_path / "download.mp4"
    media_path.write_bytes(b"media")
    info_path = tmp_path / "download.info.json"
    info_path.write_text(
        '{"id":"direct","title":"Direct file","extractor":"generic"}',
        encoding="utf-8",
    )

    YtDlpClient._overlay_info_json(
        media_path,
        {
            "id": "AlbumOne-clipOne",
            "title": "Album title",
            "extractor": "gallery",
            "extractor_key": "Gallery",
            "webpage_url": "https://www.gallery.example/a/AlbumOne",
            "download_url": "https://v1.gallery.example/ignored.mp4",
        },
    )

    metadata = json.loads(info_path.read_text(encoding="utf-8"))
    assert metadata["id"] == "AlbumOne-clipOne"
    assert metadata["title"] == "Album title"
    assert metadata["extractor"] == "gallery"
    assert metadata["webpage_url"] == "https://www.gallery.example/a/AlbumOne"
    assert "download_url" not in metadata


async def test_group_download_uses_protected_media_url_and_post_referer(
    config: Config,
    database: Database,
    monkeypatch,
) -> None:
    creator_id = database.upsert_creator(
        name="Sample Studio",
        extractor="group",
        external_id="sample.studio",
    )
    post_url = "https://groups.example/posts/101"
    media_url = "https://media.example/uploads/videos/first.mp4"
    video_id, _ = database.upsert_video(
        extractor="group",
        media_id="101",
        source_url=post_url,
        title="Sample Studio - First clip",
        creator_id=creator_id,
        creator_name="Sample Studio",
        thumbnail_url="https://media.example/uploads/first.webp",
        raw_metadata={
            "ie_key": "Group",
            "download_url": media_url,
            "referer": post_url,
            "channel_id": "sample.studio",
            "uploader_id": "sample.studio",
        },
    )
    service = DwnshelfService(config, database)
    captured: dict = {}

    async def fake_download(**kwargs) -> Path:
        captured.update(kwargs)
        destination = Path(kwargs["destination"])
        destination.mkdir(parents=True, exist_ok=True)
        media_path = destination / "First clip [101].mp4"
        media_path.write_bytes(b"media")
        return media_path

    monkeypatch.setattr(service.ytdlp, "download", fake_download)
    monkeypatch.setattr(service, "_repair_video_file", lambda *_args, **_kwargs: None)

    await service._download("download-job", video_id)

    assert captured["url"] == media_url
    assert captured["referer"] == post_url
    assert captured["metadata_overrides"]["extractor"] == "group"
    assert captured["metadata_overrides"]["webpage_url"] == post_url
    assert database.get_video(video_id)["status"] == "available"


async def test_probe_ingest_skips_existing_available_file(config: Config, database: Database) -> None:
    creator_id = database.upsert_creator(name="Alice", external_id="UC1")
    existing_id, _ = database.upsert_video(
        extractor="samplevideo", media_id="one12345678", source_url="https://short.example/one12345678",
        title="Already here", creator_id=creator_id, creator_name="Alice", status="available",
        file_path=str(config.library_dir / "already.mkv"),
    )
    service = DwnshelfService(config, database)
    job_id = database.create_job("discover_url", payload={"url": "https://video.example/@alice"})
    probe = ProbeResult(
        url="https://video.example/@alice",
        kind="channel",
        metadata={
            "_type": "playlist", "title": "Alice videos", "channel": "Alice",
            "channel_id": "UC1", "extractor": "samplevideo",
        },
        entries=[
            {"id": "one12345678", "title": "Already here", "channel": "Alice", "channel_id": "UC1", "url": "https://short.example/one12345678"},
            {"id": "two12345678", "title": "Something new", "channel": "Alice", "channel_id": "UC1", "url": "https://short.example/two12345678"},
        ],
    )
    await service._ingest_probe(job_id, probe, True, None)
    jobs = database.list_jobs()
    download_jobs = [job for job in jobs if job["kind"] == "download_video"]
    assert len(download_jobs) == 1
    assert download_jobs[0]["video_id"] != existing_id
    assert database.stats()["videos"] == 2


async def test_probe_ingest_persists_collection_source_category(
    config: Config, database: Database
) -> None:
    service = DwnshelfService(config, database)
    job_id = database.create_job(
        "discover_url",
        payload={"url": "https://www.gallery.example/search?q=alice", "category": "collection"},
    )
    probe = ProbeResult(
        url="https://www.gallery.example/search?q=alice",
        kind="channel",
        metadata={"title": "Alice search", "channel": "Alice", "extractor": "gallery"},
        entries=[],
    )

    await service._ingest_probe(job_id, probe, False, None, "collection")

    assert database.list_sources(category="collection")[0]["category"] == "collection"
    assert database.count_sources(category="standard") == 0


async def test_late_refresh_cannot_recreate_a_deleted_source(
    config: Config, database: Database
) -> None:
    creator_id = database.upsert_creator(name="Deleted Source", extractor="generic")
    source_id = database.upsert_source(
        url="https://example.com/deleted-source",
        kind="channel",
        title="Deleted Source",
        creator_id=creator_id,
        auto_download=False,
    )
    service = DwnshelfService(config, database)
    job_id = database.create_job("sync_source", source_id=source_id)
    probe = ProbeResult(
        url="https://example.com/deleted-source",
        kind="channel",
        metadata={"title": "Deleted Source", "channel": "Deleted Source"},
        entries=[],
    )

    assert database.delete_source(source_id) is not None
    with pytest.raises(SourceDeletedError):
        await service._ingest_probe(job_id, probe, False, source_id)

    assert database.get_source(source_id) is None
    assert database.count_sources() == 0


async def test_claimed_refresh_is_cancelled_when_its_source_is_deleted(
    config: Config, database: Database
) -> None:
    creator_id = database.upsert_creator(name="Claimed Source")
    source_id = database.upsert_source(
        url="https://example.com/claimed-source",
        kind="channel",
        title="Claimed Source",
        creator_id=creator_id,
        auto_download=False,
    )
    job_id = database.create_job("sync_source", source_id=source_id)
    claimed = database.claim_next_job()
    assert claimed is not None and claimed["id"] == job_id
    assert database.delete_source(source_id)["jobs_cancelled"] == 0

    await DwnshelfService(config, database)._execute_job(claimed)

    job = next(item for item in database.list_jobs() if item["id"] == job_id)
    assert job["status"] == "cancelled"
    assert job["message"] == "Cancelled because the source was deleted"


def test_distinct_media_ids_with_the_same_title_remain_distinct(
    database: Database,
) -> None:
    creator_id = database.upsert_creator(name="Alice", extractor="gallery")
    first_id, first_created = database.upsert_video(
        extractor="gallery",
        media_id="AlbumOne-clip",
        source_url="https://www.gallery.example/a/AlbumOne",
        title="Repeated album title",
        creator_id=creator_id,
        creator_name="Alice",
    )
    second_id, second_created = database.upsert_video(
        extractor="gallery",
        media_id="AlbumTwo-clip",
        source_url="https://www.gallery.example/a/AlbumTwo",
        title="Repeated album title",
        creator_id=creator_id,
        creator_name="Alice",
    )

    assert first_created is True
    assert second_created is True
    assert first_id != second_id
    assert database.stats()["videos"] == 2


async def test_probe_ingest_keeps_flat_playlist_thumbnail(
    config: Config, database: Database
) -> None:
    service = DwnshelfService(config, database)
    job_id = database.create_job(
        "discover_url", payload={"url": "https://video.example/@alice"}
    )
    probe = ProbeResult(
        url="https://video.example/@alice",
        kind="channel",
        metadata={"_type": "playlist", "channel": "Alice", "channel_id": "UC1"},
        entries=[
            {
                "id": "thumb123456",
                "title": "A new upload",
                "channel": "Alice",
                "channel_id": "UC1",
                "thumbnails": [
                    {"url": "https://img.example/small.jpg", "width": 120},
                    {"url": "https://img.example/large.jpg", "width": 640},
                ],
            }
        ],
    )

    await service._ingest_probe(job_id, probe, False, None)

    videos = database.list_videos(status="discovered")
    assert videos[0]["thumbnail_url"] == "https://img.example/large.jpg"


async def test_resolves_and_caches_thumbnail_for_flat_video(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="flat-video",
        source_url="https://example.com/watch/flat-video",
        title="Flat video",
        creator_id=creator_id,
        creator_name="Alice",
    )
    service = DwnshelfService(config, database)
    calls = 0

    async def fake_metadata(_: str) -> dict:
        nonlocal calls
        calls += 1
        return {
            "thumbnail": "https://img.example/flat.jpg",
            "duration": 12.5,
        }

    monkeypatch.setattr(service.ytdlp, "video_metadata", fake_metadata)

    first = await service.resolve_remote_thumbnail(database.get_video(video_id))
    second = await service.resolve_remote_thumbnail(database.get_video(video_id))

    assert first == second == "https://img.example/flat.jpg"
    assert calls == 1
    hydrated = database.get_video(video_id)
    assert hydrated["thumbnail_url"] == "https://img.example/flat.jpg"
    assert hydrated["duration_seconds"] == 12.5


async def test_background_thumbnail_hydration_deduplicates_visible_cards(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="background-flat-video",
        source_url="https://example.com/watch/background-flat-video",
        title="Background flat video",
        creator_id=creator_id,
        creator_name="Alice",
    )
    service = DwnshelfService(config, database)
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def fake_resolve(_: dict) -> str:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return "https://img.example/background.jpg"

    monkeypatch.setattr(service, "resolve_remote_thumbnail", fake_resolve)
    video = database.get_video(video_id)
    service.hydrate_remote_thumbnail_in_background(video)
    service.hydrate_remote_thumbnail_in_background(video)
    await started.wait()

    assert calls == 1
    assert list(service._thumbnail_hydration_tasks) == [video_id]
    release.set()
    await next(iter(service._thumbnail_hydration_tasks.values()))
    assert service._thumbnail_hydration_tasks == {}


async def test_background_thumbnail_hydration_bounds_pending_work(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Bounded Background Thumbnails")
    service = DwnshelfService(config, database)
    release = asyncio.Event()

    async def fake_resolve(_: dict) -> str:
        await release.wait()
        return "https://img.example/background.jpg"

    monkeypatch.setattr(service, "resolve_remote_thumbnail", fake_resolve)
    for index in range(service._thumbnail_hydration_pending_limit + 3):
        video_id, _ = database.upsert_video(
            extractor="generic",
            media_id=f"bounded-background-{index}",
            source_url=f"https://example.com/watch/bounded-background-{index}",
            title=f"Bounded background {index}",
            creator_id=creator_id,
            creator_name="Bounded Background Thumbnails",
        )
        service.hydrate_remote_thumbnail_in_background(database.get_video(video_id))

    assert len(service._thumbnail_hydration_tasks) == service._thumbnail_hydration_pending_limit
    release.set()
    await asyncio.gather(*service._thumbnail_hydration_tasks.values())
    assert service._thumbnail_hydration_tasks == {}


async def test_background_remote_hydration_fills_missing_duration_when_thumbnail_exists(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Duration Hydration")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="duration-hydration",
        source_url="https://example.com/watch/duration-hydration",
        title="Duration hydration",
        creator_id=creator_id,
        creator_name="Duration Hydration",
        thumbnail_url="https://img.example/already-known.jpg",
    )
    service = DwnshelfService(config, database)

    async def fake_metadata(_: str) -> dict:
        return {"duration": 87.5}

    monkeypatch.setattr(service.ytdlp, "video_metadata", fake_metadata)
    service.hydrate_remote_details_in_background(database.get_video(video_id))
    await next(iter(service._thumbnail_hydration_tasks.values()))

    hydrated = database.get_video(video_id)
    assert hydrated["thumbnail_url"] == "https://img.example/already-known.jpg"
    assert hydrated["duration_seconds"] == 87.5


def test_thumbnail_url_supports_full_and_flat_metadata() -> None:
    assert thumbnail_url({"thumbnail": "https://img.example/direct.jpg"}) == (
        "https://img.example/direct.jpg"
    )
    assert thumbnail_url(
        {
            "thumbnail": "javascript:alert(1)",
            "thumbnails": [
                {"url": "https://img.example/one.jpg"},
                {"url": "https://img.example/two.jpg"},
            ],
        }
    ) == "https://img.example/two.jpg"


async def test_import_materializes_sources_before_metadata_refresh(config: Config, database: Database) -> None:
    service = DwnshelfService(config, database)
    job_id = database.create_job("import_ytdl_sub", payload={})
    await service._import_ytdl_sub(
        job_id,
        {
            "yaml_text": "Group:\n  Alice: https://example.com/profile/alice/videos/\n  Bob: https://example.com/profile/bob/videos/",
            "auto_download": False,
        },
    )
    assert {source["title"] for source in database.list_sources()} == {"Bob", "Alice"}
    sync_jobs = [job for job in database.list_jobs() if job["kind"] == "sync_source"]
    assert len(sync_jobs) == 2
    assert all(source["auto_download"] == 0 for source in database.list_sources())


async def test_import_reuses_normalized_existing_creator_directory(
    config: Config, database: Database
) -> None:
    existing_creator_id = database.upsert_creator(
        name="Studio Dawn", extractor="generic", directory_name="Studio Dawn"
    )
    unused_creator_id = database.upsert_creator(name="Unused import placeholder", extractor="imported")
    service = DwnshelfService(config, database)
    job_id = database.create_job("import_ytdl_sub", payload={})

    await service._import_ytdl_sub(
        job_id,
        {
            "yaml_text": "studio-dawn: https://example.com/profile/studio-dawn/videos/",
            "auto_download": False,
        },
    )

    source = database.list_sources()[0]
    assert source["creator_id"] == existing_creator_id
    assert source["creator_name"] == "Studio Dawn"
    assert unused_creator_id not in {creator["id"] for creator in database.list_creators()}


async def test_sync_uses_imported_creator_when_probe_omits_uploader(
    config: Config, database: Database
) -> None:
    service = DwnshelfService(config, database)
    creator_id = database.upsert_creator(name="Imported Alice", extractor="imported")
    source_id = database.upsert_source(
        url="https://example.com/profile/alice/videos/",
        kind="channel",
        title="Imported Alice",
        creator_id=creator_id,
        auto_download=False,
        metadata={"imported_from": "ytdl-sub"},
    )
    job_id = database.create_job("sync_source", source_id=source_id)
    probe = ProbeResult(
        url="https://example.com/profile/alice/videos/",
        kind="channel",
        metadata={"_type": "playlist", "title": "Latest videos", "extractor": "generic"},
        entries=[
            {
                "id": "video-1",
                "title": "A newly discovered video",
                "url": "https://example.com/watch/video-1",
                "extractor": "generic",
            }
        ],
    )

    await service._ingest_probe(job_id, probe, False, source_id)

    videos = database.list_videos(status="discovered")
    assert len(videos) == 1
    assert videos[0]["creator_name"] == "Imported Alice"
    assert database.get_source(source_id)["creator_name"] == "Imported Alice"


async def test_stream_flat_playlist_entries_keep_platform_and_viewkey(
    config: Config, database: Database
) -> None:
    service = DwnshelfService(config, database)
    job_id = database.create_job(
        "discover_url", payload={"url": "https://www.stream.example/creator/alice/videos"}
    )
    probe = ProbeResult(
        url="https://www.stream.example/creator/alice/videos",
        kind="channel",
        metadata={
            "_type": "playlist",
            "extractor_key": "StreamPagedVideoList",
            "title": "Alice videos",
            "uploader": "Alice",
        },
        entries=[
            {
                "title": "First video",
                "url": "https://www.stream.example/watch?viewkey=clip-first",
            },
            {
                "title": "Second video",
                "url": "https://www.stream.example/watch?viewkey=clip-second",
            },
        ],
    )

    await service._ingest_probe(job_id, probe, False, None)

    videos = database.list_videos(status="discovered")
    assert {(video["extractor"], video["media_id"]) for video in videos} == {
        ("stream", "clip-first"),
        ("stream", "clip-second"),
    }


def test_stream_extractor_family_and_viewkey_are_canonicalized() -> None:
    assert canonical_extractor({"extractor_key": "StreamPagedVideoList"}) == "stream"
    assert canonical_extractor({"ie_key": "Stream"}) == "stream"
    assert media_id(
        {"url": "https://www.stream.example/watch?viewkey=clip-test"}, "stream"
    ) == "clip-test"


async def test_flat_entries_reuse_existing_media_creator_and_remove_stale_duplicates(
    config: Config, database: Database
) -> None:
    actual_creator_id = database.upsert_creator(
        name="River Notes",
        extractor="stream",
        external_id="river-notes",
        directory_name="Rivernotes",
    )
    available_id, _ = database.upsert_video(
        extractor="stream",
        media_id="clip-existing",
        source_url="https://www.stream.example/watch?viewkey=clip-existing",
        title="Already archived",
        creator_id=actual_creator_id,
        creator_name="River Notes",
        file_path=str(config.library_dir / "Rivernotes" / "existing.mp4"),
        status="available",
    )
    placeholder_id = database.upsert_creator(name="Rivernotes", extractor="imported")
    source_id = database.upsert_source(
        url="https://www.stream.example/creator/river-notes",
        kind="channel",
        title="Rivernotes",
        creator_id=placeholder_id,
        auto_download=False,
    )
    stale_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id=None,
        source_url="https://www.stream.example/watch?viewkey=clip-existing",
        title="Already archived",
        creator_id=placeholder_id,
        creator_name="Rivernotes",
        raw_metadata={"ie_key": "Stream"},
    )
    database.link_source_video(source_id, stale_id, 1)
    service = DwnshelfService(config, database)
    job_id = database.create_job("sync_source", source_id=source_id)
    probe = ProbeResult(
        url="https://www.stream.example/creator/river-notes",
        kind="channel",
        metadata={"_type": "playlist", "title": "river-notes videos"},
        entries=[
            {
                "ie_key": "Stream",
                "title": "Already archived",
                "url": "https://www.stream.example/watch?viewkey=clip-existing",
            },
            {
                "ie_key": "Stream",
                "title": "A genuinely new upload",
                "url": "https://www.stream.example/watch?viewkey=clip-new",
            },
        ],
    )

    await service._ingest_probe(job_id, probe, False, source_id)

    videos = database.list_videos(limit=20)
    assert len(videos) == 2
    assert database.get_video(stale_id) is None
    assert database.get_video(available_id)["status"] == "available"
    assert {(video["extractor"], video["media_id"]) for video in videos} == {
        ("stream", "clip-existing"),
        ("stream", "clip-new"),
    }
    assert {video["creator_id"] for video in videos} == {actual_creator_id}
    assert database.get_source(source_id)["creator_id"] == actual_creator_id


def test_cookie_file_is_only_used_when_present(config: Config) -> None:
    cookie_file = config.data_dir / "cookies.txt"
    client = YtDlpClient("yt-dlp", config.data_dir, cookie_file=cookie_file)
    assert client._authentication_arguments() == []
    cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    assert client._authentication_arguments() == ["--cookies", str(cookie_file)]


def test_service_stages_read_only_cookie_copy(config: Config, database: Database) -> None:
    source = config.data_dir / "source-cookies.txt"
    source.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    source.chmod(0o400)
    service = DwnshelfService(replace(config, cookie_file=source), database)
    staged = service.ytdlp.cookie_file
    assert staged == config.data_dir / "runtime-cookies.txt"
    assert staged.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")
    assert staged.stat().st_mode & 0o777 == 0o600


def test_service_passes_a_dedicated_cookie_file_to_the_adapter_plugin(
    config: Config, database: Database
) -> None:
    dedicated = config.data_dir / "group-cookies.txt"
    dedicated.write_text(
        "# Netscape HTTP Cookie File\n"
        ".groups.example\tTRUE\t/\tTRUE\t4102444800\tc_user\tsaved-user\n"
        ".groups.example\tTRUE\t/\tTRUE\t4102444800\txs\tsaved-session\n",
        encoding="utf-8",
    )
    service = DwnshelfService(
        replace(config, plugin_cookie_file=dedicated),
        database,
    )
    adapter = next(
        item
        for item in service.ytdlp.source_adapters
        if isinstance(item, GroupSourceAdapter)
    )
    assert adapter.cookie_file == dedicated
    assert adapter.has_login_cookies(dedicated)


def test_interactive_jobs_are_claimed_before_background_source_refreshes(
    database: Database,
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="video-1",
        source_url="https://example.com/video-1",
        title="Video one",
        creator_id=creator_id,
        creator_name="Alice",
    )
    source_id = database.upsert_source(
        url="https://example.com/profile/alice",
        kind="channel",
        title="Alice",
        creator_id=creator_id,
        auto_download=False,
    )
    database.create_job("sync_source", source_id=source_id)
    database.create_job("import_ytdl_sub", payload={"yaml_text": ""})
    database.create_job("download_video", video_id=video_id)

    assert database.claim_next_job()["kind"] == "download_video"
    assert database.claim_next_job()["kind"] == "import_ytdl_sub"
    assert database.claim_next_job()["kind"] == "sync_source"


def test_job_deduplication_includes_the_requested_payload(
    database: Database,
) -> None:
    creator_id = database.upsert_creator(name="Payload Test")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="payload-test",
        source_url="https://example.com/payload-test",
        title="Payload test",
        creator_id=creator_id,
        creator_name="Payload Test",
    )
    thumbnail = {"duration_mode": "none", "thumbnail_mode": "regenerate"}
    duration = {"duration_mode": "refresh", "thumbnail_mode": "none"}

    first = database.create_job(
        "repair_video", video_id=video_id, payload=thumbnail, deduplicate=True
    )
    repeated = database.create_job(
        "repair_video",
        video_id=video_id,
        payload=dict(reversed(list(thumbnail.items()))),
        deduplicate=True,
    )
    different = database.create_job(
        "repair_video", video_id=video_id, payload=duration, deduplicate=True
    )

    assert repeated == first
    assert different != first
    assert len(database.list_jobs()) == 2


async def test_queued_deletion_rejects_a_changed_reviewed_set(
    config: Config,
    database: Database,
) -> None:
    creator_id = database.upsert_creator(name="Deletion Review")
    media = config.library_dir / "reviewed.mp4"
    media.write_bytes(b"still here")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="reviewed-delete",
        source_url="https://example.com/reviewed-delete",
        title="Reviewed delete",
        creator_id=creator_id,
        creator_name="Deletion Review",
        file_path=str(media),
        status="available",
    )
    database.mark_video_ignored(video_id)

    with pytest.raises(ValueError, match="reviewed video set changed"):
        await DwnshelfService(config, database)._delete_videos(
            "unused-job-id", {"video_ids": [video_id]}
        )

    assert media.is_file()


async def test_queued_deletion_rejects_file_metadata_drift(
    config: Config,
    database: Database,
) -> None:
    creator_id = database.upsert_creator(name="Deletion Drift")
    media = config.library_dir / "drift.mp4"
    media.write_bytes(b"reviewed bytes")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="drift-delete",
        source_url="https://example.com/drift-delete",
        title="Deletion drift",
        creator_id=creator_id,
        creator_name="Deletion Drift",
        file_path=str(media),
        file_size_bytes=media.stat().st_size,
        status="available",
    )
    reviewed = database.available_videos_for_repair([video_id])
    service = DwnshelfService(config, database)
    token = service.review_deletion_token(reviewed)
    media.write_bytes(b"replacement bytes with different on-disk identity")

    with pytest.raises(ValueError, match="reviewed video files changed"):
        await service._delete_videos(
            "unused-job-id",
            {"video_ids": [video_id], "review_token": token},
        )

    assert media.read_bytes() == b"replacement bytes with different on-disk identity"


def test_initialization_links_existing_creators_as_primary_accounts(database: Database) -> None:
    creator_id = database.upsert_creator(
        name="Existing creator", extractor="samplevideo", external_id="existing-channel"
    )
    with database.connect() as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version=4")
        connection.execute("DROP TABLE creator_accounts")

    database.initialize()

    creator = database.get_creator(creator_id)
    assert creator is not None
    assert creator["account_count"] == 1
    assert creator["accounts"][0]["external_id"] == "existing-channel"
    assert creator["accounts"][0]["is_primary"] == 1


async def test_confirmed_delete_removes_sidecars_and_keeps_ignored_guard(
    config: Config, database: Database
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    media = config.library_dir / "Alice" / "clip.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"media")
    sidecars = [
        media.with_name("clip.info.json"),
        media.with_name("clip.description"),
        media.with_name("clip.en.vtt"),
        media.with_name("clip.thumbnail.jpg"),
    ]
    for sidecar in sidecars:
        sidecar.write_bytes(b"sidecar")
    unrelated = media.with_name("clip-two.mp4")
    unrelated.write_bytes(b"keep")
    video_id, _ = database.upsert_video(
        extractor="samplevideo", media_id="delete-me", source_url="https://example.com/delete-me",
        title="Clip", creator_id=creator_id, creator_name="Alice", duration_seconds=12,
        file_path=str(media), thumbnail_path=str(sidecars[-1]), status="available",
    )
    service = DwnshelfService(config, database)
    preview_dir = service._preview_cache_directory(video_id)
    preview_dir.mkdir(parents=True)
    preview_cache_file = preview_dir / f"{video_id}-{media.stat().st_size}-0.jpg"
    preview_cache_file.write_bytes(b"preview")
    reviewed = database.available_videos_for_repair([video_id])
    review_token = service.review_deletion_token(reviewed)
    job_id = database.create_job(
        "delete_videos",
        payload={"video_ids": [video_id], "review_token": review_token},
    )

    await service._delete_videos(
        job_id, {"video_ids": [video_id], "review_token": review_token}
    )

    assert not media.exists()
    assert all(not sidecar.exists() for sidecar in sidecars)
    assert not preview_cache_file.exists()
    assert unrelated.read_bytes() == b"keep"
    video = database.get_video(video_id)
    assert video and video["status"] == "ignored"
    assert video["file_path"] is None

    # A later channel refresh must not queue the intentionally deleted item again.
    same_id, created = database.upsert_video(
        extractor="samplevideo", media_id="delete-me", source_url="https://example.com/delete-me",
        title="Clip", creator_id=creator_id, creator_name="Alice",
    )
    assert created is False
    assert same_id == video_id
    assert database.get_video(video_id)["status"] == "ignored"


async def test_creator_delete_removes_sources_cancels_downloads_and_blocks_future_entries(
    config: Config, database: Database
) -> None:
    creator_id = database.upsert_creator(
        name="Wrong Channel", extractor="samplevideo", external_id="wrong-channel"
    )
    source_id = database.upsert_source(
        url="https://example.com/wrong-channel",
        kind="channel",
        title="Wrong Channel",
        creator_id=creator_id,
        auto_download=True,
    )
    media = config.library_dir / "Wrong Channel" / "clip.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"media")
    media.with_name("clip.info.json").write_bytes(b"metadata")
    available_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="wrong-existing",
        source_url="https://example.com/wrong-existing",
        title="Existing clip",
        creator_id=creator_id,
        creator_name="Wrong Channel",
        file_path=str(media),
        status="available",
    )
    pending_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="wrong-pending",
        source_url="https://example.com/wrong-pending",
        title="Pending clip",
        creator_id=creator_id,
        creator_name="Wrong Channel",
    )
    pending_job = database.create_job(
        "download_video", source_id=source_id, video_id=pending_id
    )
    service = DwnshelfService(config, database)
    review_token = service.creator_deletion_preview(creator_id)["review_token"]
    delete_job = database.create_job(
        "delete_videos",
        payload={
            "video_ids": [available_id],
            "creator_id": creator_id,
            "review_token": review_token,
        },
    )

    await service._delete_videos(
        delete_job,
        {
            "video_ids": [available_id],
            "creator_id": creator_id,
            "review_token": review_token,
        },
    )

    assert not media.exists()
    assert not media.with_name("clip.info.json").exists()
    assert database.get_source(source_id) is None
    assert database.get_video(available_id)["status"] == "ignored"
    assert database.get_video(pending_id)["status"] == "ignored"
    assert next(job for job in database.list_jobs() if job["id"] == pending_job)["status"] == "cancelled"
    assert database.get_creator(creator_id) is None
    excluded = database.get_creator(creator_id, include_excluded=True)
    assert excluded and excluded["excluded"] == 1

    # A playlist refresh can encounter this channel again, but its stable identity
    # remains excluded and new catalog entries are ignored instead of downloaded.
    same_creator_id = database.upsert_creator(
        name="Wrong Channel Renamed", extractor="samplevideo", external_id="wrong-channel"
    )
    assert same_creator_id == creator_id
    future_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="wrong-future",
        source_url="https://example.com/wrong-future",
        title="Future clip",
        creator_id=same_creator_id,
        creator_name="Wrong Channel Renamed",
    )
    assert database.get_video(future_id)["status"] == "ignored"
    assert future_id not in {video["id"] for video in database.list_videos()}


def test_repairs_duration_and_regenerates_thumbnail(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    media = config.library_dir / "Alice" / "repair.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"pretend-video")
    video_id, _ = database.upsert_video(
        extractor="samplevideo", media_id="repair-me", source_url="https://example.com/repair-me",
        title="Repair", creator_id=creator_id, creator_name="Alice",
        file_path=str(media), status="available",
    )
    monkeypatch.setattr("dwnshelf.service.probe_duration", lambda *_: 42.25)
    monkeypatch.setattr("dwnshelf.service.probe_stream_types", lambda *_: {"video"})

    def fake_ffmpeg(arguments: list[str], **_: object) -> SimpleNamespace:
        Path(arguments[-1]).write_bytes(b"generated-jpeg")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("dwnshelf.service.subprocess.run", fake_ffmpeg)
    service = DwnshelfService(config, database)
    result = service._repair_video_file(
        database.get_video(video_id), duration_mode="refresh", thumbnail_mode="regenerate"
    )

    assert result["duration_seconds"] == 42.25
    assert Path(result["thumbnail_path"]).read_bytes() == b"generated-jpeg"
    repaired = database.get_video(video_id)
    assert repaired["duration_seconds"] == 42.25
    assert repaired["file_size_bytes"] == len(b"pretend-video")


def test_generates_evenly_spaced_preview_frames_once(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Preview Test")
    media = config.library_dir / "Preview Test" / "preview.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"pretend-video")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="preview-frame",
        source_url=None,
        title="Preview frame",
        creator_id=creator_id,
        creator_name="Preview Test",
        duration_seconds=90,
        file_path=str(media),
        file_size_bytes=media.stat().st_size,
        status="available",
    )
    calls: list[list[str]] = []

    def fake_ffmpeg(arguments: list[str], **_: object) -> SimpleNamespace:
        calls.append(arguments)
        Path(arguments[-1]).write_bytes(b"generated-preview")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("dwnshelf.service.subprocess.run", fake_ffmpeg)
    service = DwnshelfService(config, database)
    video = database.get_video(video_id)

    first = service.resolve_preview_frame(video, 3)
    second = service.resolve_preview_frame(video, 3)

    assert first == second
    assert first.read_bytes() == b"generated-preview"
    assert config.preview_cache_dir in first.parents
    assert len(calls) == 1
    arguments = calls[0]
    assert arguments[arguments.index("-ss") + 1] == "40.000"
    assert arguments[arguments.index("-map") + 1] == "0:v:0"
    assert "scale=480:-2" in arguments[arguments.index("-vf") + 1]
    with pytest.raises(ValueError, match="out of range"):
        service.resolve_preview_frame(video, service.PREVIEW_FRAME_COUNT)


def test_generates_waveform_thumbnail_for_audio_only_file(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    media = config.library_dir / "Alice" / "音声 💚.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"pretend-audio")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="audio-only",
        source_url=None,
        title="音声 💚",
        creator_id=creator_id,
        creator_name="Alice",
        file_path=str(media),
        status="available",
    )
    monkeypatch.setattr("dwnshelf.service.probe_stream_types", lambda *_: {"audio"})
    calls: list[list[str]] = []

    def fake_ffmpeg(arguments: list[str], **_: object) -> SimpleNamespace:
        calls.append(arguments)
        Path(arguments[-1]).write_bytes(b"waveform-jpeg")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("dwnshelf.service.subprocess.run", fake_ffmpeg)
    service = DwnshelfService(config, database)

    result = service._repair_video_file(
        database.get_video(video_id), duration_mode="none", thumbnail_mode="missing"
    )

    assert "showwavespic" in calls[0][calls[0].index("-lavfi") + 1]
    assert str(media) in calls[0]
    assert Path(result["thumbnail_path"]).read_bytes() == b"waveform-jpeg"


def test_thumbnail_output_uses_safe_name_for_long_unicode_title(
    config: Config, database: Database
) -> None:
    service = DwnshelfService(config, database)
    media = config.library_dir / (("長い名前💚" * 30) + ".mp4")

    output = service._thumbnail_output_path(media, 42)

    assert output.name == "dwnshelf-42.thumbnail.jpg"
    assert len(os.fsencode(output.name)) <= 255


async def test_library_repair_continues_after_one_file_fails(
    config: Config, database: Database, monkeypatch
) -> None:
    creator_id = database.upsert_creator(name="Alice")
    video_ids: list[int] = []
    for index in range(2):
        media = config.library_dir / "Alice" / f"clip-{index}.mp4"
        media.parent.mkdir(parents=True, exist_ok=True)
        media.write_bytes(b"media")
        video_id, _ = database.upsert_video(
            extractor="generic",
            media_id=f"clip-{index}",
            source_url=None,
            title=f"Clip {index}",
            creator_id=creator_id,
            creator_name="Alice",
            file_path=str(media),
            status="available",
        )
        video_ids.append(video_id)
    service = DwnshelfService(config, database)
    repaired_ids: list[int] = []

    def fake_repair(video: dict, **_: str) -> dict:
        repaired_ids.append(int(video["id"]))
        if int(video["id"]) == video_ids[0]:
            raise RuntimeError("broken stream")
        return {}

    monkeypatch.setattr(service, "_repair_video_file", fake_repair)
    job_id = database.create_job("repair_library", payload={})

    with pytest.raises(RuntimeError, match="1 failed"):
        await service._repair_library(
            job_id,
            {
                "video_ids": video_ids,
                "duration_mode": "none",
                "thumbnail_mode": "missing",
            },
        )

    assert repaired_ids == video_ids
