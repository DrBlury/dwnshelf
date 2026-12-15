from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from dwnshelf.config import Config
from dwnshelf.db import Database
from dwnshelf.library import LibraryIndexer


def test_initialize_migrates_an_existing_catalog_for_favorites(config: Config) -> None:
    schema_path = Path(__file__).parents[1] / "dwnshelf" / "schema.sql"
    legacy_schema = schema_path.read_text(encoding="utf-8").replace(
        "    favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0, 1)),\n"
        "    favorited_at TEXT,\n",
        "",
    ).replace("    thumbnail_version INTEGER NOT NULL DEFAULT 0,\n", "")
    legacy_schema = legacy_schema.replace("    display_title TEXT,\n", "").replace(
        "    category TEXT NOT NULL DEFAULT 'standard' CHECK (category IN ('standard', 'collection')),\n",
        "",
    )
    with sqlite3.connect(config.database_path) as connection:
        connection.executescript(legacy_schema)
        connection.execute(
            "INSERT INTO videos(title, thumbnail_path) VALUES ('Legacy thumbnail', '/library/legacy.jpg')"
        )

    database = Database(config.database_path)
    database.initialize()
    with database.connect() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(videos)").fetchall()
        }
        indexes = {
            row["name"] for row in connection.execute("PRAGMA index_list(videos)").fetchall()
        }
        thumbnail_version = connection.execute(
            "SELECT thumbnail_version FROM videos WHERE title='Legacy thumbnail'"
        ).fetchone()["thumbnail_version"]
        source_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sources)").fetchall()
        }
        source_indexes = {
            row["name"] for row in connection.execute("PRAGMA index_list(sources)").fetchall()
        }

    assert {"favorite", "favorited_at", "thumbnail_version", "display_title"} <= columns
    assert "idx_videos_favorite" in indexes
    assert "idx_videos_status_newest" in indexes
    assert "idx_videos_status_recently_added" in indexes
    assert thumbnail_version == 1
    assert "category" in source_columns
    assert "idx_sources_category" in source_indexes
    with database.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM video_search WHERE video_search MATCH 'legacy'"
        ).fetchone()[0] == 1


def test_recently_added_is_the_default_video_order(database: Database) -> None:
    creator_id = database.upsert_creator(name="Sort Test")
    recently_added_id, _ = database.upsert_video(
        extractor="generic",
        media_id="recently-added",
        source_url="https://example.com/recently-added",
        title="Recently added old upload",
        creator_id=creator_id,
        creator_name="Sort Test",
        upload_date="20200101",
        status="available",
    )
    newest_upload_id, _ = database.upsert_video(
        extractor="generic",
        media_id="newest-upload",
        source_url="https://example.com/newest-upload",
        title="Older addition new upload",
        creator_id=creator_id,
        creator_name="Sort Test",
        upload_date="20260825",
        status="available",
    )
    with database.connect() as connection:
        connection.execute(
            "UPDATE videos SET downloaded_at=? WHERE id=?",
            ("2026-08-26T12:00:00+00:00", recently_added_id),
        )
        connection.execute(
            "UPDATE videos SET downloaded_at=? WHERE id=?",
            ("2026-08-20T12:00:00+00:00", newest_upload_id),
        )

    assert database.list_videos(status="available")[0]["id"] == recently_added_id
    assert (
        database.list_videos(status="available", sort="newest")[0]["id"]
        == newest_upload_id
    )


def test_trigram_search_index_tracks_video_and_creator_changes(database: Database) -> None:
    creator_id = database.upsert_creator(
        name="Craft Creator", extractor="generic", external_id="craft-creator"
    )
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="search-index-video",
        source_url="https://example.com/search-index-video",
        title="Original pottery title",
        creator_id=creator_id,
        creator_name="Craft Creator",
        status="available",
    )

    assert database.count_videos(query="craft", status="available") == 1
    assert database.list_videos(query="pottery", status="available")[0]["id"] == video_id

    database.upsert_video(
        extractor="generic",
        media_id="search-index-video",
        source_url="https://example.com/search-index-video",
        title="Renamed masquerade title",
        creator_id=creator_id,
        creator_name="Craft Creator",
        status="available",
    )
    database.upsert_creator(
        name="Studio Artist", extractor="generic", external_id="craft-creator"
    )

    assert database.count_videos(query="pottery", status="available") == 0
    assert database.count_videos(query="masquerade", status="available") == 1
    assert database.count_videos(query="studio", status="available") == 1


def test_thumbnail_cache_version_only_changes_with_the_thumbnail(database: Database) -> None:
    creator_id = database.upsert_creator(name="Cache Test")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="cache-version",
        source_url="https://example.com/cache-version",
        title="Cached thumbnail",
        creator_id=creator_id,
        creator_name="Cache Test",
        thumbnail_path="/library/cache-thumb.jpg",
        status="available",
    )
    initial = database.get_video(video_id)["thumbnail_version"]
    assert initial == 1

    database.upsert_video(
        extractor="generic",
        media_id="cache-version",
        source_url="https://example.com/cache-version",
        title="Cached thumbnail refreshed",
        creator_id=creator_id,
        creator_name="Cache Test",
    )
    database.set_video_favorite(video_id, True)
    database.update_video_file_details(video_id, duration_seconds=12)
    database.update_video_file_details(video_id, thumbnail_path="/library/cache-thumb.jpg")
    assert database.get_video(video_id)["thumbnail_version"] == initial

    database.update_video_file_details(
        video_id,
        thumbnail_path="/library/cache-thumb.jpg",
        thumbnail_changed=True,
    )
    assert database.get_video(video_id)["thumbnail_version"] == initial + 1

    database.update_video_file_details(video_id, thumbnail_path="/library/new-thumb.jpg")
    assert database.get_video(video_id)["thumbnail_version"] == initial + 2


def test_indexes_sidecars_and_legacy_files_without_duplicates(config: Config, database: Database) -> None:
    creator = config.library_dir / "Alice"
    creator.mkdir()
    rich_media = creator / "A rich video [abc123XYZ01].mkv"
    rich_media.write_bytes(b"media")
    rich_media.with_name("A rich video [abc123XYZ01]-thumb.jpg").write_bytes(b"thumbnail")
    rich_media.with_name("A rich video [abc123XYZ01].info.json").write_text(
        json.dumps(
            {
                "id": "abc123XYZ01",
                "title": "A rich video",
                "channel": "Alice",
                "channel_id": "UC-ALICE",
                "extractor": "samplevideo",
                "webpage_url": "https://www.video.example/watch?v=abc123XYZ01",
                "tags": ["Workshop", "DIY"],
            }
        ),
        encoding="utf-8",
    )
    legacy_media = creator / "Legacy recording.mp4"
    legacy_media.write_bytes(b"media")

    indexer = LibraryIndexer(database, config.library_dir)
    first = indexer.scan()
    second = indexer.scan()

    assert first == {"files_seen": 2, "indexed": 2, "with_metadata": 1, "legacy": 1}
    assert second["indexed"] == 2
    assert database.stats()["videos"] == 2
    assert database.stats()["available"] == 2
    assert {tag["name"] for tag in database.list_tags()} == {"Workshop", "DIY"}

    creator_id = database.upsert_creator(name="Alice", external_id="UC-ALICE")
    video_id, created = database.upsert_video(
        extractor="samplevideo",
        media_id="abc123XYZ01",
        source_url="https://www.video.example/watch?v=abc123XYZ01",
        title="A rich video",
        creator_id=creator_id,
        creator_name="Alice",
    )
    video = database.get_video(video_id)
    assert created is False
    assert video and video["status"] == "available"
    assert video["file_path"] == str(rich_media.resolve())
    assert video["thumbnail_path"].endswith("-thumb.jpg")
    assert video["file_size_bytes"] == len(b"media")


def test_legacy_creator_title_match_prevents_remote_duplicate(config: Config, database: Database) -> None:
    creator = config.library_dir / "Some Creator"
    creator.mkdir()
    media = creator / "A Thing We Saved.mp4"
    media.write_bytes(b"media")
    LibraryIndexer(database, config.library_dir).scan()

    creator_id = database.upsert_creator(name="Some Creator")
    video_id, created = database.upsert_video(
        extractor="samplevideo",
        media_id="newRemoteId1",
        source_url="https://www.video.example/watch?v=newRemoteId1",
        title="A Thing We Saved",
        creator_id=creator_id,
        creator_name="Some Creator",
    )
    assert created is False
    assert database.get_video(video_id)["status"] == "available"
    assert database.stats()["videos"] == 1


def test_scan_resolves_a_merged_channel_id_to_the_kept_creator(
    config: Config, database: Database
) -> None:
    kept_id = database.upsert_creator(
        name="Current Creator", extractor="samplevideo", external_id="current-channel"
    )
    old_id = database.upsert_creator(
        name="Old Creator", extractor="samplevideo", external_id="old-channel"
    )
    database.merge_creators(old_id, kept_id)

    creator_directory = config.library_dir / "Old Creator"
    creator_directory.mkdir()
    media = creator_directory / "From the old channel [old123video].mp4"
    media.write_bytes(b"media")
    media.with_name("From the old channel [old123video].info.json").write_text(
        json.dumps(
            {
                "id": "old123video",
                "title": "From the old channel",
                "channel": "Renamed Side Channel",
                "channel_id": "old-channel",
                "extractor": "samplevideo",
            }
        ),
        encoding="utf-8",
    )

    LibraryIndexer(database, config.library_dir).scan()

    creators = database.list_creators()
    assert len(creators) == 1
    assert creators[0]["id"] == kept_id
    assert creators[0]["name"] == "Current Creator"
    assert next(
        account for account in creators[0]["accounts"]
        if account["external_id"] == "old-channel"
    )["name"] == "Renamed Side Channel"
    assert database.list_videos()[0]["creator_id"] == kept_id


def test_migration_repairs_flat_stream_catalog_entries(
    config: Config, database: Database
) -> None:
    actual_creator_id = database.upsert_creator(
        name="River Notes", extractor="stream", directory_name="Rivernotes"
    )
    media = config.library_dir / "Rivernotes" / "saved.mp4"
    media.parent.mkdir()
    media.write_bytes(b"media")
    available_id, _ = database.upsert_video(
        extractor="stream",
        media_id="clip-saved",
        source_url="https://www.stream.example/watch?viewkey=clip-saved",
        title="Saved",
        creator_id=actual_creator_id,
        creator_name="River Notes",
        file_path=str(media),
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
    duplicate_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id=None,
        source_url="https://www.stream.example/watch?viewkey=clip-saved",
        title="Saved",
        creator_id=placeholder_id,
        creator_name="Rivernotes",
        raw_metadata={"ie_key": "Stream"},
    )
    missing_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id=None,
        source_url="https://www.stream.example/watch?viewkey=clip-missing",
        title="Missing",
        creator_id=placeholder_id,
        creator_name="Rivernotes",
        raw_metadata={"ie_key": "Stream"},
    )
    overwritten_media = config.library_dir / "Rivernotes" / "overwritten.mp4"
    overwritten_media.write_bytes(b"media")
    overwritten_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="old-flat-id",
        source_url="https://www.stream.example/watch?viewkey=clip-overwritten",
        title="Overwritten platform",
        creator_id=actual_creator_id,
        creator_name="River Notes",
        file_path=str(overwritten_media),
        status="available",
        raw_metadata={"ie_key": "Stream"},
    )
    database.link_source_video(source_id, duplicate_id, 1)
    database.link_source_video(source_id, missing_id, 2)
    with database.connect() as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version=5")

    database.initialize()

    assert database.get_video(duplicate_id) is None
    assert database.get_video(available_id)["status"] == "available"
    repaired_missing = database.get_video(missing_id)
    assert repaired_missing["extractor"] == "stream"
    assert repaired_missing["media_id"] == "clip-missing"
    assert repaired_missing["creator_id"] == actual_creator_id
    repaired_overwritten = database.get_video(overwritten_id)
    assert repaired_overwritten["extractor"] == "stream"
    assert repaired_overwritten["media_id"] == "clip-overwritten"
    assert repaired_overwritten["file_path"] == str(overwritten_media)
    assert database.get_source(source_id)["creator_id"] == actual_creator_id


def test_scan_preserves_library_edits_and_watch_state(config: Config, database: Database) -> None:
    media = config.library_dir / "recording.mp4"
    media.write_bytes(b"untouched media")
    metadata = media.with_suffix(".info.json")
    metadata.write_text(json.dumps({"title": "Original name", "duration": 120}))
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    video_id = database.list_videos()[0]["id"]
    database.set_display_title(video_id, "Weekend trip")
    database.save_playback("local", video_id, position=36, duration=120)
    collection_id = database.save_collection(name="Family", video_ids=[video_id])
    metadata.write_text(json.dumps({"title": "Updated name", "duration": 120}))
    indexer.scan()
    video, = database.list_videos(viewer="local", collection_id=collection_id, query="weekend")
    assert video["id"] == video_id
    assert video["title"] == "Updated name"
    assert video["display_title"] == "Weekend trip"
    assert video["position_seconds"] == 36
    assert media.read_bytes() == b"untouched media"
