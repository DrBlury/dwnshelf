from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from dwnshelf.config import Config
from dwnshelf.db import Database
from dwnshelf.library import LibraryIndexer, probe_duration, probe_stream_types


def write_media(root: Path, name: str, metadata: dict | None = None) -> Path:
    media = root / "Creator" / name
    media.parent.mkdir(exist_ok=True)
    media.write_bytes(b"media")
    if metadata is not None:
        media.with_suffix(".info.json").write_text(json.dumps(metadata), encoding="utf-8")
    return media


def add_video(database: Database, creator_id: int, media_id: str, **values) -> int:
    return database.upsert_video(
        extractor="generic", media_id=media_id, source_url=f"https://example.com/{media_id}",
        title=media_id, creator_id=creator_id, creator_name="Creator", **values,
    )[0]


def test_scanner_preserves_distinct_saved_files_with_repeated_titles(
    config: Config, database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {"duration": 5})
    paths = [
        write_media(config.library_dir, f"{index}.mp4", {
            "id": f"video-{index}", "title": "Repeated title", "channel": "Creator",
        })
        for index in range(2)
    ]
    # ID-less recordings also need independent catalog entries even when their
    # extensions differ and filename normalization produces the same title.
    paths.extend([
        write_media(config.library_dir, "Legacy recording.mp4"),
        write_media(config.library_dir, "Legacy recording.mkv"),
    ])
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    indexer.scan()
    videos = database.list_videos()
    assert len(videos) == len(paths)
    assert {video["file_path"] for video in videos} == {str(path) for path in paths}
    assert {video["media_id"] for video in videos if video["media_id"]} == {"video-0", "video-1"}


def test_scanner_preserves_alternate_files_for_the_same_remote_id(
    config: Config, database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {"duration": 5})
    paths = [
        write_media(config.library_dir, name, {"id": "same-id", "title": "Saved", "channel": "Creator"})
        for name in ("first.mp4", "second.webm")
    ]
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    indexer.scan()
    videos = database.list_videos()
    assert {video["file_path"] for video in videos} == {str(path) for path in paths}
    assert sum(video["media_id"] == "same-id" for video in videos) == 1


def test_scanner_does_not_revive_ignored_or_excluded_items(
    config: Config, database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {"duration": 5})
    creator_id = database.upsert_creator(name="Creator", external_id="channel-id")
    ignored_id = add_video(database, creator_id, "ignored")
    database.mark_video_ignored(ignored_id)
    write_media(config.library_dir, "ignored.mp4", {
        "id": "ignored", "channel": "Creator", "channel_id": "channel-id",
    })
    LibraryIndexer(database, config.library_dir).scan()
    assert database.get_video(ignored_id)["status"] == "ignored"
    assert database.get_video(ignored_id)["file_path"] is None
    database.set_creator_excluded(creator_id, True)
    write_media(config.library_dir, "new.mp4", {
        "id": "new", "channel": "Creator", "channel_id": "channel-id",
    })
    LibraryIndexer(database, config.library_dir).scan()
    assert database.stats()["available"] == 0
    assert database.stats()["videos"] == 0


def test_scanner_preserves_known_identity_and_tags_without_sidecar(
    config: Config, database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {"duration": 5})
    media = write_media(config.library_dir, "Saved.mp4")
    creator_id = database.upsert_creator(name="Renamed Creator", extractor="archive", external_id="archive-id")
    video_id, _ = database.upsert_video(
        extractor="archive", media_id="archive-video", title="Saved",
        source_url="https://archive.example/123456789", creator_id=creator_id,
        creator_name="Renamed Creator", file_path=str(media), status="available",
        raw_metadata={"tags": ["keep me"]},
    )
    LibraryIndexer(database, config.library_dir).scan()
    video = database.get_video(video_id)
    assert video["extractor"] == "archive"
    assert video["media_id"] == "archive-video"
    assert video["creator_id"] == creator_id
    assert len(database.list_creators()) == 1
    assert database.list_tags()[0]["name"] == "keep me"


def test_scanner_handles_malformed_sidecar_values(
    config: Config, database: Database, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {"duration": 12.5})
    write_media(config.library_dir, "Fallback.mp4", {
        "id": ["bad"], "title": {"bad": "title"}, "extractor": ["samplevideo"],
        "channel": {"bad": "creator"}, "channel_id": ["bad"], "duration": float("inf"),
        "upload_date": ["bad"], "description": {"bad": "description"},
        "tags": ["valid", {"bad": "tag"}],
    })
    LibraryIndexer(database, config.library_dir).scan()
    video = database.list_videos()[0]
    assert video["title"] == "Fallback"
    assert video["creator_name"] == "Creator"
    assert video["media_id"] is None
    assert video["duration_seconds"] == 12.5
    assert video["upload_date"] is None
    assert video["description"] is None
    assert database.list_tags()[0]["name"] == "valid"


def test_scanner_confines_media_sidecars_and_thumbnails(
    config: Config, database: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    probed: list[Path] = []
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda path, *_: probed.append(path) or {"duration": 5})
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside")
    (config.library_dir / "escaped.mp4").symlink_to(outside)
    media = write_media(config.library_dir, "Inside.mp4")
    sidecar = tmp_path / "outside.info.json"
    sidecar.write_text('{"title": "outside metadata"}', encoding="utf-8")
    media.with_suffix(".info.json").symlink_to(sidecar)
    media.with_suffix(".jpg").symlink_to(outside)
    result = LibraryIndexer(database, config.library_dir).scan()
    assert result["files_seen"] == 1
    assert probed == [media]
    video = database.list_videos()[0]
    assert video["title"] == "Inside"
    assert video["metadata_path"] is None
    assert video["thumbnail_path"] is None


@pytest.mark.parametrize("value", ["inf", "nan", "-1", "not a duration"])
def test_media_probes_reject_invalid_durations_and_disable_network_protocols(
    value: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(command, **_):
        commands.append(command)
        return SimpleNamespace(stdout=value)

    monkeypatch.setattr("dwnshelf.library.subprocess.run", run)
    assert probe_duration(Path("/library/video.mp4")) is None
    probe_stream_types(Path("/library/video.mp4"))
    for command in commands:
        assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"


def test_same_platform_creator_ids_and_non_latin_names_remain_distinct(database: Database) -> None:
    first = database.upsert_creator(name="Shared Name", external_id="channel-one")
    second = database.upsert_creator(name="Shared Name", external_id="channel-two")
    assert first != second
    assert database.upsert_creator(name="名称") != database.upsert_creator(name="別名")


def test_creator_rename_updates_legacy_matching_keys(database: Database) -> None:
    creator_id = database.upsert_creator(name="Old", external_id="stable-id")
    saved_id, _ = database.upsert_video(
        extractor="samplevideo", media_id=None, source_url=None, title="Saved",
        creator_id=creator_id, creator_name="Old", status="available",
    )
    database.upsert_creator(name="New", external_id="stable-id")
    discovered_id, created = database.upsert_video(
        extractor="samplevideo", media_id="found-id", source_url="https://example.com/video",
        title="Saved", creator_id=creator_id, creator_name="New",
    )
    assert discovered_id == saved_id
    assert not created


def test_job_deduplication_is_atomic_across_connections(database: Database) -> None:
    ready = Barrier(8)

    def create(_):
        ready.wait(timeout=10)
        return database.create_job("scan_library", deduplicate=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        job_ids = list(pool.map(create, range(8)))
    assert len(set(job_ids)) == 1
    assert database.count_jobs() == 1


def test_complete_empty_source_removes_stale_links_but_preserves_favorites(database: Database) -> None:
    creator_id = database.upsert_creator(name="Creator")
    source_id = database.upsert_source(
        url="https://example.com/source", kind="channel", title="Creator",
        creator_id=creator_id, auto_download=False,
    )
    stale_id = add_video(database, creator_id, "stale")
    favorite_id = add_video(database, creator_id, "favorite")
    saved_id = add_video(database, creator_id, "saved", status="available", file_path="/library/saved.mp4")
    database.set_video_favorite(favorite_id, True)
    for video_id in (stale_id, favorite_id, saved_id):
        database.link_source_video(source_id, video_id, None)
    database.reconcile_source_videos(source_id, [])
    assert database.get_video(stale_id) is None
    assert database.get_video(favorite_id)["favorite"] == 1
    assert database.get_video(saved_id)["status"] == "available"
    assert database.list_sources()[0]["video_count"] == 0


def test_source_reconciliation_handles_more_ids_than_sqlite_bind_limit(database: Database) -> None:
    source_id = database.upsert_source(
        url="https://example.com/source", kind="channel", title="Creator",
        creator_id=None, auto_download=False,
    )
    original_connect = database.connect

    @contextmanager
    def limited_connect():
        with original_connect() as connection:
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 64)
            yield connection

    database.connect = limited_connect
    database.reconcile_source_videos(source_id, list(range(1, 200)))
    assert database.get_source(source_id) is not None


def test_upload_sort_compares_upload_dates_and_discovery_timestamps(database: Database) -> None:
    creator_id = database.upsert_creator(name="Creator")
    older = add_video(database, creator_id, "older", upload_date="20260831")
    unknown = add_video(database, creator_id, "unknown")
    newer = add_video(database, creator_id, "newer", upload_date="20260909")
    with database.connect() as connection:
        connection.execute(
            "UPDATE videos SET discovered_at='2026-09-08T12:00:00+00:00' WHERE id=?", (unknown,)
        )
    assert [video["id"] for video in database.list_videos(sort="newest")] == [newer, unknown, older]
    assert [video["id"] for video in database.list_videos(sort="oldest")] == [older, unknown, newer]


@pytest.mark.parametrize("query", ["%", "_", "\\"])
def test_short_search_treats_wildcard_characters_literally(database: Database, query: str) -> None:
    creator_id = database.upsert_creator(name="Creator")
    add_video(database, creator_id, "ordinary")
    match = add_video(database, creator_id, f"literal-{query}")
    assert database.count_videos(query=query) == 1
    assert [video["id"] for video in database.list_videos(query=query)] == [match]


@pytest.mark.parametrize("duration", [float("inf"), float("nan"), -1, "invalid"])
def test_catalog_does_not_persist_invalid_durations(database: Database, duration) -> None:
    creator_id = database.upsert_creator(name="Creator")
    video_id = add_video(database, creator_id, "invalid-duration", duration_seconds=duration)
    assert database.get_video(video_id)["duration_seconds"] is None
    database.update_video_file_details(video_id, duration_seconds=12.5)
    database.update_video_file_details(video_id, duration_seconds=duration)
    database.update_video_remote_details(video_id, duration_seconds=duration)
    assert database.get_video(video_id)["duration_seconds"] == 12.5


def test_migration_normalizes_sort_index_and_legacy_invalid_durations(database: Database) -> None:
    creator_id = database.upsert_creator(name="Creator")
    video_id = add_video(database, creator_id, "legacy")
    with database.connect() as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version=13")
        connection.execute("UPDATE videos SET duration_seconds=? WHERE id=?", (float("inf"), video_id))
        connection.execute("DROP INDEX idx_videos_status_newest")
        connection.execute(
            "CREATE INDEX idx_videos_status_newest "
            "ON videos(status, COALESCE(upload_date, discovered_at) DESC, id DESC)"
        )
    database.initialize()
    database.initialize()
    assert database.get_video(video_id)["duration_seconds"] is None
    assert database.count_videos(query="legacy") == 1
    with database.connect() as connection:
        definition = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='idx_videos_status_newest'"
        ).fetchone()[0]
        assert "CASE WHEN length(upload_date)=8" in definition
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_jobs_table_migration_rolls_back_on_failure(database: Database) -> None:
    job_id = database.create_job("scan_library")
    with database.connect() as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version=3")
        connection.execute("PRAGMA ignore_check_constraints=ON")
        connection.execute("UPDATE jobs SET kind='unsupported-legacy-kind' WHERE id=?", (job_id,))
    with pytest.raises(sqlite3.IntegrityError):
        database.initialize()
    with database.connect() as connection:
        assert connection.execute("SELECT id FROM jobs").fetchone()[0] == job_id
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE name='jobs_v3'"
        ).fetchone() is None


@pytest.mark.parametrize("excluded_target", [False, True])
def test_creator_merge_cannot_remove_exclusion_tombstones(
    database: Database, excluded_target: bool,
) -> None:
    source = database.upsert_creator(name="Source", external_id="source-id")
    target = database.upsert_creator(name="Target", external_id="target-id")
    excluded_id = target if excluded_target else source
    database.set_creator_excluded(excluded_id, True)
    with pytest.raises(LookupError):
        database.merge_creators(source, target)
    assert database.get_creator(excluded_id, include_excluded=True)["excluded"] == 1
    assert len(database.list_creators(include_excluded=True)) == 2
