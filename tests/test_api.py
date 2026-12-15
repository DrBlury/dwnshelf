from __future__ import annotations

import inspect
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from dwnshelf.config import Config
from dwnshelf.main import create_app


def test_blocking_mutation_does_not_stall_health_requests(config: Config, monkeypatch) -> None:
    app = create_app(config)
    entered = Event()
    release = Event()
    create_job = app.state.database.create_job

    def blocked_create_job(*args, **kwargs):
        entered.set()
        assert release.wait(5), "Test did not release the blocked database operation"
        return create_job(*args, **kwargs)

    monkeypatch.setattr(app.state.database, "create_job", blocked_create_job)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as pool:
        mutation = pool.submit(client.post, "/api/library/scan")
        assert entered.wait(2)
        try:
            health = pool.submit(client.get, "/api/health")
            assert health.result(timeout=2).status_code == 200
        finally:
            release.set()
        assert mutation.result(timeout=2).status_code == 202


def test_request_body_limit_is_enforced_before_parsing(config: Config) -> None:
    limited = replace(config, max_request_body_bytes=1_048_576)
    with TestClient(create_app(limited)) as client:
        declared = client.post(
            "/api/import/ytdl-sub/preview",
            content=b"x" * (limited.max_request_body_bytes + 1),
            headers={"content-type": "application/json"},
        )

        def chunks():
            for _ in range(17):
                yield b"x" * 65_536

        chunked = client.post(
            "/api/import/ytdl-sub/preview",
            content=chunks(),
            headers={"content-type": "application/json"},
        )
    assert declared.status_code == 413
    assert chunked.status_code == 413
    assert chunked.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "path",
    [
        "/api/videos/9223372036854775808",
        "/api/videos?creator_id=9223372036854775808",
        "/api/videos?offset=9223372036854775808",
        "/api/sources?offset=9223372036854775808",
        "/api/jobs?offset=9223372036854775808",
        "/api/creators/9223372036854775808/delete-preview",
    ],
)
def test_out_of_range_database_parameters_are_validation_errors(config: Config, path: str) -> None:
    with TestClient(create_app(config)) as client:
        assert client.get(path).status_code == 422


def test_out_of_range_bulk_video_ids_do_not_queue_work(config: Config) -> None:
    app = create_app(config)
    with TestClient(app) as client:
        response = client.post("/api/videos/bulk-delete", json={"video_ids": [2**63]})
        assert response.status_code == 422
        assert app.state.database.list_jobs() == []


def test_public_api_omits_internal_paths_metadata_and_job_payloads(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Projection Test")
    source_id = database.upsert_source(
        url="https://example.com/projection-source",
        kind="channel",
        title="Projection source",
        creator_id=creator_id,
        auto_download=False,
        metadata={"private": "source metadata"},
    )
    media = config.library_dir / "projection.mp4"
    media.write_bytes(b"media")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="projection-video",
        source_url="https://example.com/projection-video",
        title="Projection video",
        creator_id=creator_id,
        creator_name="Projection Test",
        description="large private description",
        file_path=str(media),
        raw_metadata={"private": "video metadata"},
        status="available",
    )
    database.create_job(
        "import_ytdl_sub",
        source_id=source_id,
        video_id=video_id,
        payload={"yaml_text": "secret and potentially large"},
    )

    with TestClient(app) as client:
        video = client.get(f"/api/videos/{video_id}").json()
        source = client.get("/api/sources").json()[0]
        job = client.get("/api/jobs").json()[0]

    assert not {
        "file_path",
        "metadata_path",
        "thumbnail_path",
        "raw_metadata_json",
        "description",
        "content_key",
        "creator_directory",
    } & video.keys()
    assert "metadata_json" not in source
    assert "payload_json" not in job
    assert "video_thumbnail_path" not in job


def test_health_static_and_source_queue(config: Config) -> None:
    app = create_app(config)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert len(health.json()["asset_version"]) == 16
        assert "library_dir" not in health.json()
        assert "thumbnail_cache" not in health.json()
        assert "cookies_configured" not in health.json()
        assert "no-cache" in client.get("/").headers["cache-control"]
        asset_version = health.json()["asset_version"]
        versioned_asset = client.get(f"/static/app.js?v={asset_version}")
        assert versioned_asset.headers["cache-control"] == (
            "public, max-age=31536000, immutable"
        )
        assert client.get("/static/app.js").headers["cache-control"] == "no-cache"
        assert client.get("/static/app.js?v=stale").headers["cache-control"] == (
            "no-cache"
        )
        cache = client.get("/api/cache")
        assert cache.status_code == 200
        assert set(cache.json()) == {
            "thumbnail",
            "preview",
            "last_maintained_at",
            "maintenance_running",
        }
        assert "directory" not in json.dumps(cache.json())
        assert client.post("/api/cache/trim").status_code == 200

        rejected = client.post(
            "/api/sources", json={"url": "http://127.0.0.1/video", "auto_download": True}
        )
        assert rejected.status_code == 422

        queued = client.post(
            "/api/sources",
            json={"url": "https://www.video.example/watch?v=abc123XYZ01", "auto_download": False},
        )
        assert queued.status_code == 202
        jobs = client.get("/api/jobs").json()
        assert jobs[0]["kind"] == "discover_url"
        assert jobs[0]["status"] == "queued"

        collection = client.post(
            "/api/sources",
            json={
                "url": "https://www.gallery.example/search?q=sample+studio",
                "auto_download": False,
                "category": "collection",
            },
        )
        assert collection.status_code == 202
        collection_job = next(
            job for job in app.state.database.list_jobs()
            if job["id"] == collection.json()["job_id"]
        )
        collection_payload = json.loads(collection_job["payload_json"])
        assert collection_payload["category"] == "collection"
        assert collection_payload["plugin_id"] == "extended-sources"


def test_collection_endpoints_offer_paginated_responses_without_breaking_lists(
    config: Config,
) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Pagination Test")
    for index in range(5):
        database.upsert_video(
            extractor="generic",
            media_id=f"page-video-{index}",
            source_url=f"https://example.com/videos/{index}",
            title=f"Video {index}",
            creator_id=creator_id,
            creator_name="Pagination Test",
        )
    for index in range(3):
        source_id = database.upsert_source(
            url=f"https://example.com/channels/{index}",
            kind="channel",
            title=f"Channel {index}",
            creator_id=creator_id,
            auto_download=False,
        )
        database.create_job("sync_source", source_id=source_id)

    with TestClient(app) as client:
        assert isinstance(client.get("/api/videos").json(), list)
        video_page = client.get(
            "/api/videos",
            params={"paginated": True, "limit": 2, "offset": 2, "sort": "title"},
        ).json()
        assert video_page["total"] == 5
        assert video_page["limit"] == 2
        assert video_page["offset"] == 2
        assert [video["title"] for video in video_page["items"]] == ["Video 2", "Video 3"]

        assert isinstance(client.get("/api/sources").json(), list)
        source_page = client.get(
            "/api/sources", params={"paginated": True, "limit": 2, "offset": 1}
        ).json()
        assert source_page["total"] == 3
        assert len(source_page["items"]) == 2

        assert isinstance(client.get("/api/jobs").json(), list)
        job_page = client.get(
            "/api/jobs", params={"paginated": True, "limit": 1, "offset": 1}
        ).json()
        assert job_page["total"] == 3
        assert len(job_page["items"]) == 1


def test_video_endpoint_defaults_to_recently_added(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="API Sort Test")
    recently_added_id, _ = database.upsert_video(
        extractor="generic",
        media_id="api-recently-added",
        source_url="https://example.com/api-recently-added",
        title="Recently added old upload",
        creator_id=creator_id,
        creator_name="API Sort Test",
        upload_date="20200101",
        status="available",
    )
    newest_upload_id, _ = database.upsert_video(
        extractor="generic",
        media_id="api-newest-upload",
        source_url="https://example.com/api-newest-upload",
        title="Older addition new upload",
        creator_id=creator_id,
        creator_name="API Sort Test",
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

    with TestClient(app) as client:
        default_order = client.get("/api/videos", params={"status": "available"}).json()
        upload_order = client.get(
            "/api/videos", params={"status": "available", "sort": "newest"}
        ).json()

    assert default_order[0]["id"] == recently_added_id
    assert upload_order[0]["id"] == newest_upload_id


def test_activity_filters_downloads_active_first_with_video_details(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Visible Creator")
    source_id = database.upsert_source(
        url="https://example.com/visible-creator",
        kind="channel",
        title="Visible Creator videos",
        creator_id=creator_id,
        auto_download=True,
    )
    video_ids = []
    for index, title in enumerate(("Running video", "Waiting video", "Downloaded video")):
        video_id, _ = database.upsert_video(
            extractor="generic",
            media_id=f"activity-video-{index}",
            source_url=f"https://example.com/activity-video-{index}",
            title=title,
            creator_id=creator_id,
            creator_name="Visible Creator",
            thumbnail_url=f"https://example.com/thumb-{index}.jpg",
        )
        video_ids.append(video_id)
    with TestClient(app) as client:
        running_id = database.create_job(
            "download_video", source_id=source_id, video_id=video_ids[0]
        )
        waiting_id = database.create_job(
            "download_video", source_id=source_id, video_id=video_ids[1]
        )
        downloaded_id = database.create_job(
            "download_video", source_id=source_id, video_id=video_ids[2]
        )
        database.create_job("sync_source", source_id=source_id)
        assert database.claim_next_job()["id"] == running_id
        database.update_job(running_id, progress=0.42, message="42% · 3.1 MiB/s")
        database.update_job(downloaded_id, status="completed", progress=1, message="Downloaded")
        response = client.get(
            "/api/jobs",
            params={
                "kind": "download_video",
                "active_first": True,
                "paginated": True,
            },
        )
        other_jobs = client.get(
            "/api/jobs",
            params={"exclude_kind": "download_video", "active_first": True},
        ).json()

    assert response.status_code == 200
    activity = response.json()
    assert [job["id"] for job in activity["items"]] == [
        running_id,
        waiting_id,
        downloaded_id,
    ]
    assert activity["status_counts"] == {
        "queued": 1,
        "running": 1,
        "completed": 1,
        "failed": 0,
        "cancelled": 0,
    }
    assert activity["items"][0]["creator_name"] == "Visible Creator"
    assert activity["items"][0]["video_title"] == "Running video"
    assert activity["items"][0]["video_thumbnail_url"].endswith("thumb-0.jpg")
    assert activity["items"][0]["progress"] == 0.42
    assert all(job["kind"] != "download_video" for job in other_jobs)


def test_sources_can_be_kept_in_the_collections_section(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Separate Sources")
    database.upsert_source(
        url="https://example.com/channel/regular",
        kind="channel",
        title="Regular source",
        creator_id=creator_id,
        auto_download=False,
    )
    database.upsert_source(
        url="https://www.gallery.example/search?q=separate",
        kind="channel",
        title="Collection source",
        creator_id=creator_id,
        auto_download=False,
        category="collection",
    )

    with TestClient(app) as client:
        regular = client.get(
            "/api/sources", params={"category": "standard", "paginated": True}
        ).json()
        collections = client.get(
            "/api/sources", params={"category": "collection", "paginated": True}
        ).json()

    assert regular["total"] == 1
    assert regular["items"][0]["title"] == "Regular source"
    assert regular["items"][0]["category"] == "standard"
    assert collections["total"] == 1
    assert collections["items"][0]["title"] == "Collection source"
    assert collections["items"][0]["category"] == "collection"


def test_sources_and_collections_can_be_deleted_without_deleting_videos(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Removable Collection", extractor="gallery")
    source_id = database.upsert_source(
        url="https://www.gallery.example/search?q=removable",
        kind="channel",
        title="Removable collection source",
        creator_id=creator_id,
        auto_download=True,
        category="collection",
    )
    media = config.library_dir / "Removable Collection" / "saved.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"saved media")
    available_id, _ = database.upsert_video(
        extractor="gallery",
        media_id="saved-video",
        source_url="https://www.gallery.example/a/saved",
        title="Saved video",
        creator_id=creator_id,
        creator_name="Removable Collection",
        file_path=str(media),
        status="available",
    )
    pending_id, _ = database.upsert_video(
        extractor="gallery",
        media_id="pending-video",
        source_url="https://www.gallery.example/a/pending",
        title="Pending video",
        creator_id=creator_id,
        creator_name="Removable Collection",
    )
    database.link_source_video(source_id, available_id, 1)
    database.link_source_video(source_id, pending_id, 2)
    sync_job = database.create_job("sync_source", source_id=source_id)
    download_job = database.create_job(
        "download_video", source_id=source_id, video_id=pending_id
    )

    with TestClient(app) as client:
        response = client.delete(f"/api/sources/{source_id}")
        assert response.status_code == 200
        result = response.json()
        assert result["category"] == "collection"
        assert result["video_count"] == 2
        assert result["available_count"] == 1
        assert result["jobs_cancelled"] == 2
        assert client.get("/api/sources", params={"category": "collection"}).json() == []
        assert client.delete(f"/api/sources/{source_id}").status_code == 404

        app_js = client.get("/static/app.js").text
        assert 'data-source-delete="${source.id}"' in app_js
        assert "Its ${catalogued.toLocaleString()} catalogued video" in app_js

    assert database.get_source(source_id) is None
    assert database.get_video(available_id)["status"] == "available"
    assert database.get_video(pending_id)["status"] == "discovered"
    assert media.read_bytes() == b"saved media"
    jobs = {job["id"]: job for job in database.list_jobs()}
    assert jobs[sync_job]["status"] == "cancelled"
    assert jobs[download_job]["status"] == "cancelled"

    # Refreshing another source must not later sweep away the retained catalog entry.
    other_source_id = database.upsert_source(
        url="https://example.com/other-source",
        kind="channel",
        title="Other source",
        creator_id=creator_id,
        auto_download=False,
    )
    other_video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="other-video",
        source_url="https://example.com/other-video",
        title="Other video",
        creator_id=creator_id,
        creator_name="Removable Collection",
    )
    database.link_source_video(other_source_id, other_video_id, 1)
    database.reconcile_source_videos(other_source_id, [other_video_id])
    assert database.get_video(pending_id)["status"] == "discovered"


def test_videos_can_be_favorited_and_listed_as_a_separate_collection(
    config: Config,
) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Favorite Test")
    first_id, _ = database.upsert_video(
        extractor="generic",
        media_id="favorite-first",
        source_url="https://example.com/videos/first",
        title="First favorite",
        creator_id=creator_id,
        creator_name="Favorite Test",
    )
    second_id, _ = database.upsert_video(
        extractor="generic",
        media_id="favorite-second",
        source_url="https://example.com/videos/second",
        title="Second favorite",
        creator_id=creator_id,
        creator_name="Favorite Test",
    )

    with TestClient(app) as client:
        updated = client.patch(
            f"/api/videos/{first_id}", json={"favorite": True}
        )
        assert updated.status_code == 200
        assert updated.json()["favorite"] == 1
        assert updated.json()["favorited_at"] is not None

        client.patch(f"/api/videos/{second_id}", json={"favorite": True})
        favorites = client.get(
            "/api/videos",
            params={"favorite": True, "sort": "favorited", "paginated": True},
        ).json()
        assert favorites["total"] == 2
        assert {video["id"] for video in favorites["items"]} == {first_id, second_id}
        assert client.get("/api/stats").json()["favorites"] == 2

        removed = client.patch(
            f"/api/videos/{first_id}", json={"favorite": False}
        ).json()
        assert removed["favorite"] == 0
        assert removed["favorited_at"] is None
        assert client.get("/api/videos", params={"favorite": True}).json()[0]["id"] == second_id
        assert client.patch("/api/videos/999999", json={"favorite": True}).status_code == 404

        app_js = client.get("/static/app.js").text
        assert "library: 30, favorites: 30, newVideos: 30" in app_js
        assert "params.set('page', String(state.pagination[key].page))" in app_js
        assert "params.set('pageSize', String(state.pagination[key].size))" in app_js
        assert "route.params.get('q') || ''" in app_js
        assert "params.set('q', state.librarySearch[state.libraryMode])" in app_js
        inbox_js = client.get("/static/inbox.js").text
        assert "restoreInboxFilters(route.params)" in app_js
        assert "state.newVideosSearch = (params.get('q') || '')" in inbox_js
        assert "params.set('q', state.newVideosSearch)" in inbox_js
        assert "state.assetVersion !== result.health.asset_version" in app_js
        assert "restorePaginationFromRoute(initialRoute)" in app_js
        assert 'querySelectorAll(`[data-pagination="${key}"]`)' in app_js
        assert "renderPagination(key);" in app_js
        assert "refresh({ paginationOnly: true })" in app_js
        assert "if (!options.paginationOnly) request('stats', '/api/stats')" in app_js
        assert "video.thumbnail_version || 0" in app_js
        assert "fetchpriority=\"low\"" in app_js
        assert "priority: 'high'" in app_js
        assert "image.remove()" in app_js
        assert "document.visibilityState === 'visible'" in app_js
        assert "if (view === 'dashboard')" in app_js
        assert "request('videoPage', `/api/videos?${params}`, 'library')" in app_js
        assert "pending_download: 'true', q: state.newVideosSearch" in app_js
        assert "params.set('creator_id', creator)" in app_js
        assert "function applyDurationFilter(params, selector)" in app_js
        assert "params.set(`${direction}_duration_seconds`, String(seconds))" in app_js
        assert "includeNotDownloaded: false" in app_js
        assert "state.includeNotDownloaded ? document.querySelector('#library-status').value : 'available'" in app_js
        assert "state.includeNotDownloaded = !state.includeNotDownloaded" in app_js
        assert "tbody.innerHTML = grid ? ''" in app_js
        assert "renderSignatures" in app_js
        assert "localThumbnailUrl(video)" in app_js
        assert 'data-thumbnail-key="${escapeHtml(thumbnailKey)}"' in app_js
        assert "preserveThumbnailNodes" in app_js
        assert 'data-preview-video="${video.id}"' in app_js
        assert "scheduleNextPreviewFrame(session)" in app_js
        assert "loadPreviewFrame(session, 0)" in app_js
        assert "previewOwner(event.target)" in app_js
        assert "function renderDownloadActivity()" in app_js
        assert "collectionPlugins" in app_js
        assert "state.pluginSources" in app_js
        assert "state.selected.forEach" in app_js
        assert "data-download-job=" in app_js
        assert "kind=download_video&active_first=true" in app_js
        assert "exclude_kind: 'download_video', active_first: 'true'" in app_js
        assert "job.finished_at || job.started_at || job.created_at" in app_js
        assert "job.status === 'completed' ? 'Download completed'" in app_js
        assert 'role="progressbar"' in app_js
        assert "videoSignatureKeys.has(key) ? videoRenderValue(value) : value" in app_js
        assert "refresh({ background: true })" in app_js
        assert "api('/api/creators'), api('/api/tags')" not in app_js
        index_html = client.get("/").text
        assert 'id="download-creator-groups"' in index_html
        assert '<h2>Download activity</h2>' in index_html
        assert '<h2>Other queue work</h2>' in index_html
        assert (
            '<select class="video-filter" id="library-sort" aria-label="Sort videos">'
            '<option value="downloaded" selected>Recently added</option>'
            in index_html
        )
        assert 'id="library-include-not-downloaded"' in index_html
        assert 'id="library-include-not-downloaded" type="button" aria-pressed="false"' in index_html
        assert 'id="library-status" aria-label="Filter by status" hidden' in index_html
        assert 'id="new-videos-search" type="search"' in index_html
        assert 'id="new-videos-status" aria-label="Filter new videos by status"' in index_html
        assert 'id="new-videos-creator" aria-label="Filter new videos by creator"' in index_html
        assert 'id="new-videos-duration" aria-label="Filter new videos by duration"' in index_html
        assert 'id="new-videos-sort" aria-label="Sort new videos"' in index_html
        assert index_html.count('<optgroup label="Shorter than">') == 2
        assert index_html.count('<optgroup label="Longer than">') == 2
        assert index_html.count('value="min:3600"') == 2
        for pagination_key in (
            "library",
            "creators",
            "tags",
            "favorites",
            "newVideos",
            "sources",
            "notifications",
            "jobs",
        ):
            assert index_html.count(f'data-pagination="{pagination_key}"') == 2


def test_portrait_previews_and_player_use_decoded_media_dimensions(
    config: Config,
) -> None:
    with TestClient(create_app(config)) as client:
        app_js = client.get("/static/app.js").text
        styles = client.get("/static/styles.css").text

    assert "hasPortraitDimensions(next.naturalWidth, next.naturalHeight)" in app_js
    assert "hasPortraitDimensions(image.naturalWidth, image.naturalHeight)" in app_js
    assert "hasPortraitDimensions(player.videoWidth, player.videoHeight)" in app_js
    assert "positionFloatingPreview(session.elements.surface, session.thumb)" in app_js
    assert "existing.parentElement?.classList.toggle('portrait-media'" in app_js
    assert ".media-thumb.portrait-media > img:not(.hover-preview-frame)" in styles
    assert ".hover-preview-popover.portrait-preview" in styles
    assert ".portrait-preview > .hover-preview-frame" in styles
    assert ".video-frame.portrait-player" in styles
    assert "aspect-ratio: var(--media-aspect-ratio)" in styles


def test_mobile_layout_has_touch_safe_responsive_contract(config: Config) -> None:
    with TestClient(create_app(config)) as client:
        index_html = client.get("/").text
        app_js = client.get("/static/app.js").text
        styles = client.get("/static/styles.css").text

    assert 'aria-label="Open navigation" aria-expanded="false"' in index_html
    assert 'class="top-add-label">Add source</span>' in index_html
    assert 'class="mobile-duration"' in app_js
    assert "document.body.classList.add('sidebar-open')" in app_js
    assert "document.querySelector('#library-tools-button').hidden = mode !== 'all'" in app_js
    assert "@media (max-width: 780px)" in styles
    assert "env(safe-area-inset-bottom)" in styles
    assert ".modal-backdrop { place-items: end center" in styles
    assert ".library-table { table-layout: fixed; }" in styles
    assert ".top-add-label { display: none; }" in styles


def test_import_preview_and_settings(config: Config) -> None:
    with TestClient(create_app(config)) as client:
        preview = client.post(
            "/api/import/ytdl-sub/preview",
            json={"yaml_text": "Alice:\n  provider:\n    channel_url: https://video.example/@alice"},
        )
        assert preview.status_code == 200
        assert preview.json()["count"] == 1

        updated = client.put(
            "/api/settings",
            json={
                "download_format": "best",
                "write_subtitles": True,
                "sync_interval_hours": 12,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["write_subtitles"] is True
        assert updated.json()["sync_interval_hours"] == 12


def test_streams_library_video_with_range_requests(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Alice", directory_name="Alice")
    media = config.library_dir / "Alice" / "Season 2026" / "sample.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"0123456789")
    video_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="stream12345",
        source_url="https://example.com/video",
        title="Sample",
        creator_id=creator_id,
        creator_name="Alice",
        file_path=str(media),
        status="available",
    )
    with TestClient(app) as client:
        detail = client.get(f"/api/videos/{video_id}")
        assert detail.status_code == 200
        assert detail.json()["title"] == "Sample"

        response = client.get(
            f"/api/videos/{video_id}/stream", headers={"Range": "bytes=2-5"}
        )
        assert response.status_code == 206
        assert response.content == b"2345"
        assert response.headers["content-range"] == "bytes 2-5/10"

        missing = client.get("/api/videos/999999")
        assert missing.status_code == 404

        deep_link = client.get(f"/videos/{video_id}")
        assert deep_link.status_code == 200
        assert "Dwnshelf — media library" in deep_link.text


def test_redirects_to_cached_remote_thumbnail(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Alice")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="remote-thumb",
        source_url="https://example.com/watch/remote-thumb",
        title="Not downloaded",
        creator_id=creator_id,
        creator_name="Alice",
        thumbnail_url="https://img.example/remote.jpg",
    )
    with TestClient(app) as client:
        response = client.get(
            f"/api/videos/{video_id}/remote-thumbnail", follow_redirects=False
        )

    assert response.status_code == 302
    assert response.headers["location"] == "https://img.example/remote.jpg"


def test_missing_remote_thumbnail_hydrates_behind_an_immediate_placeholder(
    config: Config, monkeypatch
) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Background Thumbnail")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="background-thumbnail",
        source_url="https://example.com/watch/background-thumbnail",
        title="Background thumbnail",
        creator_id=creator_id,
        creator_name="Background Thumbnail",
    )
    hydrated = Event()

    async def fake_thumbnail(video: dict) -> str:
        database.update_video_remote_details(
            int(video["id"]), thumbnail_url="https://img.example/hydrated.jpg"
        )
        hydrated.set()
        return "https://img.example/hydrated.jpg"

    monkeypatch.setattr(app.state.service, "resolve_remote_thumbnail", fake_thumbnail)
    with TestClient(app) as client:
        response = client.get(f"/api/videos/{video_id}/remote-thumbnail")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/svg+xml")
        assert response.headers["cache-control"] == "no-store"
        assert hydrated.wait(timeout=1)

    assert database.get_video(video_id)["thumbnail_url"] == "https://img.example/hydrated.jpg"


def test_local_thumbnail_lookup_is_cached_and_backfilled(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Cached Thumbnails")
    media = config.library_dir / "Cached Thumbnails" / "saved.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"media")
    thumbnail = media.with_name("saved.webp")
    thumbnail.write_bytes(b"thumbnail")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="cached-thumbnail",
        source_url="https://example.com/watch/cached-thumbnail",
        title="Cached thumbnail",
        creator_id=creator_id,
        creator_name="Cached Thumbnails",
        file_path=str(media),
        status="available",
    )
    assert database.get_video(video_id)["thumbnail_path"] is None

    with TestClient(app) as client:
        stale = client.get(
            f"/api/videos/{video_id}/thumbnail?v=old-timestamp",
            follow_redirects=False,
        )
        current_version = database.get_video(video_id)["thumbnail_version"]
        assert stale.status_code == 307
        assert stale.headers["location"] == (
            f"/api/videos/{video_id}/thumbnail?v={current_version}"
        )
        response = client.get(f"/api/videos/{video_id}/thumbnail?v=first")
        assert response.status_code == 200
        assert response.content == b"thumbnail"
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert response.headers["x-thumbnail-storage"] == "ssd-cache"
        assert response.headers["server-timing"].startswith("thumbnail-resolve;dur=")

    assert database.get_video(video_id)["thumbnail_path"] == str(thumbnail.resolve())
    cached = app.state.service._thumbnail_path_cache[video_id]
    assert cached.is_file()
    assert cached.read_bytes() == b"thumbnail"
    assert config.thumbnail_cache_dir in cached.parents

    thumbnail.unlink()
    app.state.service._thumbnail_path_cache.clear()
    with TestClient(app) as client:
        cached_response = client.get(
            f"/api/videos/{video_id}/thumbnail?v={database.get_video(video_id)['thumbnail_version']}"
        )
    assert cached_response.status_code == 200
    assert cached_response.content == b"thumbnail"
    assert cached_response.headers["x-thumbnail-storage"] == "ssd-cache"


def test_generates_versioned_hover_preview_frames_on_the_ssd_cache(
    config: Config, monkeypatch
) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Preview Frames")
    media = config.library_dir / "Preview Frames" / "saved.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"pretend-video")
    video_id, _ = database.upsert_video(
        extractor="generic",
        media_id="hover-preview",
        source_url="https://example.com/watch/hover-preview",
        title="Hover preview",
        creator_id=creator_id,
        creator_name="Preview Frames",
        duration_seconds=90,
        file_path=str(media),
        file_size_bytes=media.stat().st_size,
        status="available",
    )
    calls: list[list[str]] = []

    def fake_ffmpeg(arguments: list[str], **_: object) -> object:
        calls.append(arguments)
        Path(arguments[-1]).write_bytes(b"preview-jpeg")
        return type("Result", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr("dwnshelf.service.subprocess.run", fake_ffmpeg)
    version = str(media.stat().st_size)
    with TestClient(app) as client:
        stale = client.get(
            f"/api/videos/{video_id}/preview/3?v=stale", follow_redirects=False
        )
        assert stale.status_code == 307
        assert stale.headers["location"] == (
            f"/api/videos/{video_id}/preview/3?v={version}"
        )

        response = client.get(f"/api/videos/{video_id}/preview/3?v={version}")
        assert response.status_code == 200
        assert response.content == b"preview-jpeg"
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert response.headers["x-preview-storage"] == "ssd-cache"
        assert response.headers["x-preview-frame"] == "4/8"
        assert response.headers["server-timing"].startswith("preview-resolve;dur=")

        cached = client.get(f"/api/videos/{video_id}/preview/3?v={version}")
        assert cached.content == b"preview-jpeg"
        assert client.get(f"/api/videos/{video_id}/preview/8?v={version}").status_code == 404
        assert client.get(f"/api/videos/999999/preview/0?v={version}").status_code == 404

    assert len(calls) == 1
    generated = next(config.preview_cache_dir.rglob(f"{video_id}-{version}-3.jpg"))
    assert generated.read_bytes() == b"preview-jpeg"


def test_blocking_read_routes_run_in_fastapi_threadpool(config: Config) -> None:
    app = create_app(config)
    endpoints = {
        route.path: route.endpoint
        for route in app.routes
        if getattr(route, "path", None) in {
            "/api/stats",
            "/api/videos",
            "/api/creators",
            "/api/videos/{video_id}/thumbnail",
            "/api/videos/{video_id}/preview/{frame_index}",
        }
        and "GET" in getattr(route, "methods", set())
    }

    assert set(endpoints) == {
        "/api/stats",
        "/api/videos",
        "/api/creators",
        "/api/videos/{video_id}/thumbnail",
        "/api/videos/{video_id}/preview/{frame_index}",
    }
    assert all(not inspect.iscoroutinefunction(endpoint) for endpoint in endpoints.values())


def test_browses_creators_by_platform_and_filters_videos_by_tag(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    samplevideo_creator = database.upsert_creator(
        name="Alice", extractor="samplevideo", external_id="samplevideo-alice"
    )
    archive_creator = database.upsert_creator(
        name="Bob", extractor="archive", external_id="archive-bob"
    )
    database.upsert_video(
        extractor="samplevideo",
        media_id="tagged-samplevideo",
        source_url="https://example.com/alice",
        title="Alice builds a desk",
        creator_id=samplevideo_creator,
        creator_name="Alice",
        raw_metadata={"tags": ["Woodworking", "DIY"]},
    )
    database.upsert_video(
        extractor="archive",
        media_id="tagged-archive",
        source_url="https://example.com/bob",
        title="Bob builds a chair",
        creator_id=archive_creator,
        creator_name="Bob",
        status="available",
        raw_metadata={"tags": ["woodworking", "Design"]},
    )

    with TestClient(app) as client:
        creators = client.get("/api/creators").json()
        assert [(creator["extractor"], creator["name"]) for creator in creators] == [
            ("archive", "Bob"),
            ("samplevideo", "Alice"),
        ]

        tags = client.get("/api/tags").json()
        woodworking = next(tag for tag in tags if tag["name"].lower() == "woodworking")
        assert woodworking["video_count"] == 2
        assert woodworking["available_count"] == 1

        tagged = client.get("/api/videos", params={"tag": "WOODWORKING"})
        assert tagged.status_code == 200
        assert {video["title"] for video in tagged.json()} == {
            "Alice builds a desk",
            "Bob builds a chair",
        }


def test_new_video_inbox_and_inaccessible_source_notifications(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    hydrated_video_ids: list[int] = []
    app.state.service.hydrate_remote_details_in_background = (
        lambda video: hydrated_video_ids.append(int(video["id"]))
    )
    creator_id = database.upsert_creator(
        name="News Channel", extractor="samplevideo", external_id="news-channel"
    )
    source_id = database.upsert_source(
        url="https://example.com/news-channel",
        kind="channel",
        title="News Channel",
        creator_id=creator_id,
        auto_download=False,
    )
    for index, status in enumerate(("discovered", "queued", "downloading", "failed"), start=1):
        database.upsert_video(
            extractor="samplevideo",
            media_id=f"pending-{index}",
            source_url=f"https://example.com/watch/{index}",
            title=f"Pending {index}",
            creator_id=creator_id,
            creator_name="News Channel",
            upload_date=f"2026082{index}",
            duration_seconds=index * 20,
            status=status,
        )
    for index, status in enumerate(("available", "ignored"), start=5):
        database.upsert_video(
            extractor="samplevideo",
            media_id=f"not-pending-{index}",
            source_url=f"https://example.com/watch/{index}",
            title=f"Not pending {index}",
            creator_id=creator_id,
            creator_name="News Channel",
            upload_date=f"2026082{index}",
            status=status,
        )

    failed_job = database.create_job("sync_source", source_id=source_id)
    database.update_job(
        failed_job,
        status="failed",
        message="Failed",
        error="ExtractorError: channel is unavailable",
    )
    database.mark_source_checked(source_id, "error")

    with TestClient(app) as client:
        pending = client.get(
            "/api/videos",
            params={"pending_download": True, "sort": "newest"},
        )
        assert pending.status_code == 200
        assert [video["title"] for video in pending.json()] == [
            "Pending 4", "Pending 3", "Pending 2", "Pending 1"
        ]
        assert set(hydrated_video_ids) == {
            video["id"] for video in pending.json()
        }

        filtered_pending = client.get(
            "/api/videos",
            params={
                "pending_download": True,
                "q": "Pending",
                "status": "queued",
                "creator_id": creator_id,
                "max_duration_seconds": 50,
                "sort": "shortest",
                "paginated": True,
            },
        )
        assert filtered_pending.status_code == 200
        assert filtered_pending.json()["total"] == 1
        assert [video["title"] for video in filtered_pending.json()["items"]] == [
            "Pending 2"
        ]

        sources = client.get("/api/sources").json()
        assert sources[0]["status"] == "error"
        assert sources[0]["last_sync_error"] == "ExtractorError: channel is unavailable"
        assert sources[0]["last_sync_error_at"] is not None

        inaccessible = client.get(
            "/api/sources",
            params={"status": "error", "paginated": True, "limit": 1},
        ).json()
        assert inaccessible["total"] == 1
        assert inaccessible["items"][0]["id"] == source_id

        retry = client.post("/api/sources/retry-errors")
        assert retry.status_code == 202
        assert retry.json()["source_count"] == 1
        assert retry.json()["queued"] == 1

        stats = client.get("/api/stats").json()
        assert stats["new_videos"] == 4
        assert stats["inaccessible_sources"] == 1

        refresh = client.post("/api/sources/sync")
        assert refresh.status_code == 202
        assert refresh.json()["source_count"] == 1
        assert refresh.json()["queued"] == 1
        assert any(
            job["kind"] == "sync_source" and job["status"] == "queued"
            for job in database.list_jobs()
        )


def test_duration_filters_thumbnail_and_cleanup_confirmation_are_safe(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(name="Short Clips")
    short_media = config.library_dir / "Short Clips" / "short.mp4"
    long_media = config.library_dir / "Short Clips" / "long.mp4"
    short_media.parent.mkdir(parents=True)
    short_media.write_bytes(b"short-media")
    long_media.write_bytes(b"long-media")
    thumbnail = short_media.with_name("short.webp")
    thumbnail.write_bytes(b"thumbnail")
    short_id, _ = database.upsert_video(
        extractor="samplevideo", media_id="short-video", source_url="https://example.com/short",
        title="Short video", creator_id=creator_id, creator_name="Short Clips",
        duration_seconds=12.5, thumbnail_path=str(thumbnail), file_path=str(short_media),
        file_size_bytes=short_media.stat().st_size, status="available",
    )
    long_id, _ = database.upsert_video(
        extractor="samplevideo", media_id="long-video", source_url="https://example.com/long",
        title="Long video", creator_id=creator_id, creator_name="Short Clips",
        duration_seconds=90, file_path=str(long_media), status="available",
    )

    with TestClient(app) as client:
        filtered = client.get(
            "/api/videos", params={"max_duration_seconds": 30, "sort": "shortest"}
        )
        assert filtered.status_code == 200
        assert [video["id"] for video in filtered.json()] == [short_id]

        longer = client.get(
            "/api/videos", params={"min_duration_seconds": 30, "sort": "longest"}
        )
        assert longer.status_code == 200
        assert [video["id"] for video in longer.json()] == [long_id]

        bounded = client.get(
            "/api/videos",
            params={
                "min_duration_seconds": 10,
                "max_duration_seconds": 30,
                "sort": "shortest",
            },
        )
        assert bounded.status_code == 200
        assert [video["id"] for video in bounded.json()] == [short_id]

        response = client.get(f"/api/videos/{short_id}/thumbnail")
        assert response.status_code == 200
        assert response.content == b"thumbnail"

        repair = client.post(f"/api/videos/{short_id}/thumbnail")
        assert repair.status_code == 202
        assert database.list_jobs()[0]["kind"] == "repair_video"

        preview = client.get(
            "/api/library/cleanup-preview", params={"max_duration_seconds": 30}
        ).json()
        assert preview["count"] == 1
        assert preview["total_bytes"] == len(b"short-media")
        assert preview["samples"][0]["id"] == short_id

        stale_confirmation = client.post(
            "/api/library/cleanup-short",
            json={
                "max_duration_seconds": 30,
                "expected_count": 2,
                "review_token": preview["review_token"],
            },
        )
        assert stale_confirmation.status_code == 409
        assert short_media.is_file()

        confirmed = client.post(
            "/api/library/cleanup-short",
            json={
                "max_duration_seconds": 30,
                "expected_count": 1,
                "review_token": preview["review_token"],
            },
        )
        assert confirmed.status_code == 202
        delete_job = next(
            job for job in database.list_jobs() if job["kind"] == "delete_videos"
        )
        assert delete_job["kind"] == "delete_videos"
        assert str(short_id) in delete_job["payload_json"]
        # Worker execution is deliberately disabled in this API test.
        assert short_media.is_file()


def test_merges_creators_and_preserves_all_linked_platform_identities(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    kept_id = database.upsert_creator(
        name="Current Name", extractor="samplevideo", external_id="channel-current"
    )
    merged_id = database.upsert_creator(
        name="Old Name", extractor="samplevideo", external_id="channel-old"
    )
    assert database.upsert_creator(
        name="Old Name", extractor="archive", external_id="archive-old"
    ) == merged_id
    source_id = database.upsert_source(
        url="https://example.com/old-channel",
        kind="channel",
        title="Old channel",
        creator_id=merged_id,
        auto_download=False,
    )
    media = config.library_dir / "Old Name" / "saved.mp4"
    media.parent.mkdir()
    media.write_bytes(b"saved media")
    video_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="old-video",
        source_url="https://example.com/old-video",
        title="Saved video",
        creator_id=merged_id,
        creator_name="Old Name",
        file_path=str(media),
        status="available",
    )

    with TestClient(app) as client:
        same = client.post(
            f"/api/creators/{kept_id}/merge", json={"target_creator_id": kept_id}
        )
        assert same.status_code == 422

        response = client.post(
            f"/api/creators/{merged_id}/merge", json={"target_creator_id": kept_id}
        )
        assert response.status_code == 200
        result = response.json()
        assert result["sources_moved"] == 1
        assert result["videos_moved"] == 1
        assert result["accounts_moved"] == 2

        creators = client.get("/api/creators").json()
        assert len(creators) == 1
        assert creators[0]["name"] == "Current Name"
        assert creators[0]["account_count"] == 3
        assert creators[0]["platforms"] == ["archive", "samplevideo"]
        assert {account["external_id"] for account in creators[0]["accounts"]} == {
            "channel-current", "channel-old", "archive-old"
        }

    assert database.get_source(source_id)["creator_id"] == kept_id
    assert database.get_video(video_id)["creator_id"] == kept_id
    assert media.read_bytes() == b"saved media"

    # A later username change on a merged channel resolves through its stable platform ID.
    resolved_id = database.upsert_creator(
        name="Side Channel Renamed", extractor="samplevideo", external_id="channel-old"
    )
    assert resolved_id == kept_id
    assert database.get_creator(kept_id)["name"] == "Current Name"
    old_account = next(
        account for account in database.get_creator(kept_id)["accounts"]
        if account["external_id"] == "channel-old"
    )
    assert old_account["name"] == "Side Channel Renamed"


def test_creator_deletion_requires_an_exact_preview_before_queueing(config: Config) -> None:
    app = create_app(config)
    database = app.state.database
    creator_id = database.upsert_creator(
        name="Unexpected Channel", extractor="samplevideo", external_id="unexpected-channel"
    )
    database.upsert_source(
        url="https://example.com/unexpected-channel",
        kind="channel",
        title="Unexpected Channel",
        creator_id=creator_id,
        auto_download=True,
    )
    media = config.library_dir / "Unexpected Channel" / "downloaded.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"downloaded-video")
    available_id, _ = database.upsert_video(
        extractor="samplevideo",
        media_id="unexpected-available",
        source_url="https://example.com/watch/available",
        title="Downloaded video",
        creator_id=creator_id,
        creator_name="Unexpected Channel",
        file_path=str(media),
        file_size_bytes=media.stat().st_size,
        status="available",
    )
    database.upsert_video(
        extractor="samplevideo",
        media_id="unexpected-pending",
        source_url="https://example.com/watch/pending",
        title="Pending video",
        creator_id=creator_id,
        creator_name="Unexpected Channel",
    )

    with TestClient(app) as client:
        preview_response = client.get(f"/api/creators/{creator_id}/delete-preview")
        assert preview_response.status_code == 200
        preview = preview_response.json()
        assert preview["video_count"] == 2
        assert preview["available_count"] == 1
        assert preview["source_count"] == 1
        assert preview["total_bytes"] == len(b"downloaded-video")
        assert preview["available_video_ids"] == [available_id]

        stale = client.post(
            f"/api/creators/{creator_id}/delete",
            json={
                "expected_video_count": 1,
                "expected_available_count": 1,
                "expected_source_count": 1,
                "review_token": preview["review_token"],
            },
        )
        assert stale.status_code == 409
        assert not any(job["kind"] == "delete_videos" for job in database.list_jobs())

        database.update_video_file_details(available_id, file_size_bytes=999)
        changed_after_review = client.post(
            f"/api/creators/{creator_id}/delete",
            json={
                "expected_video_count": 2,
                "expected_available_count": 1,
                "expected_source_count": 1,
                "review_token": preview["review_token"],
            },
        )
        assert changed_after_review.status_code == 409
        preview = client.get(f"/api/creators/{creator_id}/delete-preview").json()

        queued = client.post(
            f"/api/creators/{creator_id}/delete",
            json={
                "expected_video_count": 2,
                "expected_available_count": 1,
                "expected_source_count": 1,
                "review_token": preview["review_token"],
            },
        )
        assert queued.status_code == 202
        job = database.list_jobs()[0]
        assert job["kind"] == "delete_videos"
        assert json.loads(job["payload_json"])["creator_id"] == creator_id
        assert str(available_id) in job["payload_json"]

    # Confirmation only queues work; the worker owns the filesystem mutation.
    assert media.is_file()
