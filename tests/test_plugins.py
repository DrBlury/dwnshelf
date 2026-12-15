from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from dwnshelf.config import Config
from dwnshelf.db import Database
from dwnshelf.main import create_app
from dwnshelf.plugins import PluginContext, build_plugin_registry
from dwnshelf.service import DwnshelfService


def test_bundled_plugins_are_discovered_and_can_be_disabled(config: Config) -> None:
    assert not build_plugin_registry(PluginContext()).source_adapters
    registry = build_plugin_registry(PluginContext(source_profiles=config.source_profiles))

    assert len(registry.source_adapters) == 5
    assert [plugin.view_id for plugin in registry.collections] == ["collections"]
    assert registry.collection("extended-sources") is not None
    assert registry.collection_for_legacy_category("collection") is not None
    assert registry.direct_source("gallery", "Gallery")
    assert not registry.direct_source("generic", "Generic")

    disabled = build_plugin_registry(
        PluginContext(), disabled_plugins=frozenset({"extended-sources"})
    )
    assert disabled.source_adapters == ()
    assert disabled.collections == ()


def test_existing_source_rows_migrate_to_plugin_ownership(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(
        """CREATE TABLE sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        creator_id INTEGER,
        enabled INTEGER NOT NULL DEFAULT 1,
        auto_download INTEGER NOT NULL DEFAULT 1,
        category TEXT NOT NULL DEFAULT 'standard',
        status TEXT NOT NULL DEFAULT 'active',
        metadata_json TEXT NOT NULL DEFAULT '{}',
        last_checked_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    connection.execute(
        "INSERT INTO sources(url, kind, title, category) VALUES (?, ?, ?, ?)",
        ("https://example.com/legacy", "channel", "Legacy", "collection"),
    )
    connection.commit()
    connection.close()

    database = Database(path)
    database.initialize()

    source = database.list_sources()[0]
    assert source["plugin_id"] == "extended-sources"
    with database.connect() as migrated:
        indexes = {
            row["name"] for row in migrated.execute("PRAGMA index_list(sources)")
        }
    assert "idx_sources_plugin" in indexes


def test_collection_plugin_owns_api_category_and_web_view(config: Config) -> None:
    app = create_app(config)
    with TestClient(app) as client:
        response = client.post(
            "/api/sources",
            json={
                "url": "https://example.com/plugin-collection",
                "auto_download": False,
                "plugin_id": "extended-sources",
            },
        )
        assert response.status_code == 202
        job = next(
            item for item in app.state.database.list_jobs()
            if item["id"] == response.json()["job_id"]
        )
        payload = json.loads(job["payload_json"])
        assert payload["plugin_id"] == "extended-sources"
        assert payload["category"] == "collection"

        html = client.get("/").text
        assert '"view_id":"collections"' in html
        assert '"nav_label":"Source collections"' in html
        assert '"kind":"source_collection"' in html


def test_disabled_collection_plugin_rejects_new_plugin_sources(config: Config) -> None:
    disabled = replace(
        config, disabled_plugins=frozenset({"extended-sources"})
    )
    with TestClient(create_app(disabled)) as client:
        response = client.post(
            "/api/sources",
            json={
                "url": "https://example.com/plugin-collection",
                "plugin_id": "extended-sources",
            },
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "Source plugin is not enabled"


async def test_disabled_plugin_sources_are_not_scheduled_or_executed(
    config: Config,
    database,
) -> None:
    creator_id = database.upsert_creator(name="Disabled Plugin")
    source_id = database.upsert_source(
        url="https://example.com/disabled-plugin",
        kind="channel",
        title="Disabled plugin source",
        creator_id=creator_id,
        auto_download=False,
        category="collection",
        plugin_id="extended-sources",
    )
    disabled_config = replace(
        config, disabled_plugins=frozenset({"extended-sources"})
    )
    service = DwnshelfService(disabled_config, database)

    assert database.due_sources(
        6, enabled_plugin_ids=service.plugins.enabled_collection_ids
    ) == []

    job_id = database.create_job("sync_source", source_id=source_id)
    job = database.claim_next_job()
    assert job is not None
    await service._execute_job(job)
    stored = next(item for item in database.list_jobs() if item["id"] == job_id)
    assert stored["status"] == "cancelled"
    assert stored["message"] == "Cancelled because the source plugin is disabled"

    app = create_app(disabled_config)
    with TestClient(app) as client:
        assert client.post(f"/api/sources/{source_id}/sync").status_code == 409
        result = client.post("/api/sources/sync").json()
        assert result["source_count"] == 0
        assert result["queued"] == 0


def test_catalog_upgrade_preserves_links_and_pending_work(tmp_path: Path) -> None:
    path = tmp_path / "previous.sqlite3"
    schema = Path(__file__).parents[1] / "dwnshelf" / "schema.sql"
    old = schema.read_text().replace("category IN ('standard', 'collection')",
                                     "category IN ('standard', 'special')")
    with sqlite3.connect(path) as connection:
        connection.executescript(old)
        connection.executescript("""
            CREATE INDEX idx_sources_category ON sources(category, created_at DESC);
            INSERT INTO sources(id, url, kind, title, category) VALUES
                (12, 'https://studio.example/list', 'playlist', 'Sample', 'special'),
                (13, 'https://studio.example/author', 'channel', 'Sky', 'standard');
            INSERT INTO videos(id, title) VALUES (9, 'Trial');
            INSERT INTO source_videos(source_id, video_id, position) VALUES (12, 9, 3);
            INSERT INTO jobs(id, kind, source_id, payload_json) VALUES
                ('sample', 'discover_url', 12, '{"category":"special","title":"Sample"}');
        """)
    database = Database(path)
    database.initialize()
    database.initialize()
    assert database.get_source(12)["category"] == "collection"
    assert database.get_source(12)["plugin_id"] == "extended-sources"
    assert database.get_source(13)["category"] == "standard"
    assert database.get_source(13)["plugin_id"] is None
    with database.connect() as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        link = connection.execute("SELECT * FROM source_videos WHERE source_id=12").fetchone()
        assert (link["video_id"], link["position"]) == (9, 3)
        job = connection.execute("SELECT * FROM jobs WHERE id='sample'").fetchone()
        assert job["source_id"] == 12
        assert json.loads(job["payload_json"]) == {
            "category": "collection", "plugin_id": "extended-sources", "title": "Sample"
        }
        assert "previous_category" not in {
            row["name"] for row in connection.execute("PRAGMA table_info(sources)")
        }
