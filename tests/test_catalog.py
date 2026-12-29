import json

import pytest
from fastapi.testclient import TestClient

from dwnshelf.library import LibraryIndexer
from dwnshelf.main import create_app
from dwnshelf.subtitles import MAX_CAPTION_BYTES


def add(db, name="Quiet", **values):
    return db.upsert_video(
        title=name,
        extractor="demo",
        media_id=name,
        creator_id=None,
        creator_name=None,
        source_url=None,
        status=values.pop("status", "available"),
        **values,
    )[0]


def test_catalog_details_and_rescan(config):
    app = create_app(config)
    db = app.state.database
    folder = config.library_dir
    media = folder / "Lake.mp4"
    media.write_bytes(b"test media")
    metadata = {
        "title": "Original name",
        "extractor": "demo",
        "id": "demo-123",
        "duration": 12,
        "tags": [" Nature ", "Nature", 45],
        "description": "private extractor data",
        "chapters": [
            {"start_time": 5.2, "title": "Fog", "url": "private extractor data"},
            {"start_time": -1, "title": "Bad"},
            {"start_time": 15, "title": "Bad"},
            {"title": "Bad"},
            {"start_time": 5.2, "title": "Duplicate"},
            {"title": "Lake", "start_time": "0"},
            1,
            None,
        ],
    }
    (folder / "Lake.info.json").write_text(json.dumps(metadata))
    indexer = LibraryIndexer(db, folder)
    indexer.scan()
    video = db.list_videos()[0]
    other = add(db, "Coast")
    pending = add(db, "Queued", status="queued")
    item = f"/api/videos/{video['id']}"
    db.save_collection(name="Weekends", video_ids=[video["id"], other])
    with TestClient(app) as client:
        notes = {
            "synopsis": "  A cold morning.  ",
            "tags": ["Nature", "Travel", "travel"],
        }
        assert client.put(f"{item}/notes", json=notes).is_success
        assert (
            client.put(f"{item}/notes", json={**notes, "tags": [""]}).status_code == 422
        )
        indexer.scan()
        response = client.get(f"{item}/details")
        assert (
            "private extractor data" not in response.text
            and str(folder) not in response.text
        )
        details = response.json()
        assert details["video"]["title"] == "Original name"
        assert details["video"]["summary"] == details["synopsis"] == "A cold morning."
        assert details["tags"] == ["Nature", "Travel"]
        assert details["source_tags"] == ["Nature"]
        assert details["chapters"] == [
            {"start_time": 0.0, "title": "Lake"},
            {"start_time": 5.2, "title": "Fog"},
        ]
        assert [group["name"] for group in details["collections"]] == ["Weekends"]
        assert [v["id"] for v in details["related"]] == [other]
        assert [tag["video_count"] for tag in client.get("/api/tags").json()] == [1, 1]
        assert client.get("/api/videos?tag=TRAVEL&paginated=true").json()["total"] == 1
        patch = {
            "tags": ["Favorites"],
            "video_ids": [video["id"], pending],
            "action": "add",
        }
        assert client.put("/api/tags", json=patch).status_code == 404
        assert not client.get("/api/videos?tag=Favorites").json()
        patch["video_ids"] = [video["id"], other]
        assert client.put("/api/tags", json=patch).is_success
        assert len(client.get("/api/videos?tag=Favorites").json()) == 2
        patch.update(action="remove", tags=["Nature", "Favorites"])
        assert client.put("/api/tags", json=patch).is_success
        # A source tag cannot be erased by editing curated tags.
        assert len(client.get("/api/videos?tag=nature").json()) == 1
        assert client.get(f"{item}/details").json()["tags"] == ["Travel"]
        assert client.get(f"/api/videos/{pending}/details").status_code == 404
        assert client.put(f"/api/videos/{pending}/notes", json=notes).status_code == 404
    assert media.read_bytes() == b"test media"


def test_personal_watch_later_and_bookmarks(config):
    app = create_app(config)
    db = app.state.database
    a, b = add(db), add(db, "Rail")
    pending = add(db, "Queued", status="queued")
    with TestClient(app) as client:
        params = {"video_ids": [a, pending], "saved": True}
        assert client.put("/api/watch-later", json=params).status_code == 404
        path = "/api/videos?watch_later=true&sort=saved&paginated=true"
        assert client.get(path).json()["total"] == 0
        params["video_ids"] = [a, b]
        for _ in range(2):
            assert client.put("/api/watch-later", json=params).is_success
        assert client.get(path).json()["total"] == 2
        assert client.get(f"/api/videos/{a}").json()["saved_at"]
        assert client.put(
            f"/api/videos/{a}/playback", json={"watched": True}
        ).is_success
        assert client.get(path + "&watch_state=history").json()["items"][0]["id"] == a
        assert client.get(path + "&watch_state=unplayed").json()["total"] == 1
        url = f"/api/videos/{a}/bookmarks"
        item = {"label": "Dock", "position_ms": 4050}
        assert client.put(url, json={**item, "position_ms": -1}).status_code == 422
        assert client.put(url, json={**item, "label": " "}).status_code == 422
        bookmark_id = client.put(url, json=item).json()["id"]
        assert (
            client.put(url, json={**item, "label": "Arrival"}).json()["id"]
            == bookmark_id
        )
        assert client.get("/api/bookmarks?q=Quiet").json()["total"] == 1
        assert (
            client.get("/api/bookmarks?q=arrival").json()["items"][0]["position_ms"]
            == 4050
        )
        assert not client.get("/api/bookmarks?q=dock").json()["total"]
        assert client.put(
            "/api/watch-later", json={**params, "saved": False}
        ).is_success
        assert not client.get(path).json()["total"]
    with TestClient(create_app(config)) as client:
        assert (
            client.get(f"/api/videos/{a}/details").json()["bookmarks"][0]["label"]
            == "Arrival"
        )
        assert client.delete(f"/api/bookmarks/{bookmark_id}").is_success
        assert client.delete(f"/api/bookmarks/{bookmark_id}").status_code == 404
        assert client.get(f"/api/videos/{a}").json()["watched"] == 1


def test_shelves_are_live_saved_filters(config):
    app = create_app(config)
    db = app.state.database
    a = add(db, duration_seconds=200)
    add(db, "Long", duration_seconds=700)
    add(db, "Missing", duration_seconds=100, status="queued")
    with TestClient(app) as client:
        base = "/api/shelves"
        body = {
            "name": "Shorts",
            "pinned": True,
            "filters": {
                "duration": "max:300",
                "watch": "unplayed",
                "sort": "longest",
            },
        }
        for filters in [
            {"duration": "bad"},
            {"q": "\0"},
            {"creator": -1},
            {"viewer": "a"},
        ]:
            assert (
                client.post(base, json={**body, "filters": filters}).status_code == 422
            )
        saved = client.post(base, json=body)
        assert saved.status_code == 201
        key = saved.json()["id"]
        assert client.post(base, json=body).status_code == 409
        assert client.get(base).json() == [{**body, "id": key}]
        assert [
            v["id"] for v in client.get(base + "?home=true").json()[0]["items"]
        ] == [a]
        db.save_playback("local", a, watched=True)
        b = add(db, "Fresh", duration_seconds=32)
        assert [
            v["id"] for v in client.get(base + "?home=true").json()[0]["items"]
        ] == [b]
        assert client.put(f"{base}/{key}", json={**body, "pinned": False}).is_success
        assert not client.get(base + "?home=true").json()
        assert client.delete(f"{base}/{key}").is_success
        assert db.count_videos(status="available") == 3


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_subtitles_are_adjacent_confined_and_converted(config, encoding):
    app = create_app(config)
    base = config.library_dir
    media = base / "[Demo].mp4"
    media.write_bytes(b"test")
    video_id = add(app.state.database, file_path=str(media))
    (base / "[Demo].en-US.srt").write_text(
        "1\r\n00:00:01,000 --> 00:00:03,456\r\n<i>One & two</i>\r\n", encoding=encoding
    )
    (base / "[Demo].vtt").write_text("WEBVTT\n\n00:00.000 --> 00:02.000\nOpening\n")
    (base / "[Demo]A.de.vtt").write_text("Other file")
    outside = base.parent / "outside.vtt"
    outside.write_text("WEBVTT\n\nprivate")
    (base / "[Demo].de.vtt").symlink_to(outside)
    (base / "[Demo].fr.vtt").write_bytes(b"0" * (MAX_CAPTION_BYTES + 1))
    with TestClient(app) as client:
        path = f"/api/videos/{video_id}/tracks"
        response = client.get(path)
        assert str(base) not in response.text and "Demo" not in response.text
        tracks = {row["language"]: row["key"] for row in response.json()}
        assert tracks.keys() == {"en-US", "und"}
        caption = client.get(f"{path}/{tracks['en-US']}")
        assert caption.headers["content-type"].startswith("text/vtt")
        assert (
            caption.text == "WEBVTT\n\n00:00:01.000 --> 00:00:03.456\nOne &amp; two\n"
        )
        assert "Opening" in client.get(f"{path}/{tracks['und']}").text
        assert client.get(f"{path}/outside.vtt").status_code == 404
        (base / "[Demo].vtt").unlink()
        (base / "[Demo].vtt").symlink_to(outside)
        assert client.get(f"{path}/{tracks['und']}").status_code == 404


def test_imported_tag_index_tracks_changes_and_upgrade(config):
    app = create_app(config)
    db = app.state.database
    first = add(db, raw_metadata={"tags": ["One", " one ", None, "", "x" * 101]})
    second = add(db, "Another", raw_metadata={"tags": ["one", "Two"]}, status="queued")
    with TestClient(app) as client:
        assert client.put(
            f"/api/videos/{first}/notes", json={"synopsis": "", "tags": ["one", "Mine"]}
        ).is_success

    def summary():
        return {
            row["name"].lower(): (row["video_count"], row["available_count"])
            for row in db.list_tags()
        }

    assert summary() == {"one": (2, 1), "two": (1, 0), "mine": (1, 1)}
    with db.connect() as conn:
        conn.execute("UPDATE videos SET status='ignored' WHERE id=?", (first,))
    assert summary() == {"one": (1, 0), "two": (1, 0)}
    with db.connect() as conn:
        conn.execute(
            "UPDATE videos SET status='available', raw_metadata_json=? WHERE id=?",
            (json.dumps({"tags": ["Three"]}), second),
        )
        conn.execute(
            "UPDATE videos SET status='available', raw_metadata_json='{' WHERE id=?",
            (first,),
        )
    assert summary() == {"one": (1, 1), "mine": (1, 1), "three": (1, 1)}
    assert db.count_videos(tag="TWO") == 0
    assert [row["id"] for row in db.list_videos(tag="three")] == [second]
    # Simulate the last release before the tag index, including malformed sidecar data.
    with db.connect() as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version=16")
        conn.execute("DROP TRIGGER videos_tags_insert")
        conn.execute("DROP TRIGGER videos_tags_update")
        conn.execute("DROP TRIGGER videos_tags_status")
        conn.execute("DROP TABLE imported_video_tags")
        conn.execute("DROP INDEX idx_collection_order")
        conn.execute("ALTER TABLE collection_videos DROP COLUMN position")
    db.initialize()
    db.initialize()
    assert summary() == {"one": (1, 1), "mine": (1, 1), "three": (1, 1)}
    with db.connect() as conn:
        conn.execute("DELETE FROM videos WHERE id=?", (second,))
    assert summary() == {"one": (1, 1), "mine": (1, 1)}


def test_source_search_cover_and_scheduling_filters(config):
    app = create_app(config)
    db = app.state.database
    creator = db.upsert_creator(
        name="Somebody", extractor="demo", external_id="channel"
    )
    sources = []
    for i, title in enumerate(("Coast", "Harbor", "Harbor Nights", "Coastal Light")):
        sources.append(
            db.upsert_source(
                url=f"https://example.org/demo-{i}",
                title=title,
                creator_id=creator if i == 1 else None,
                kind="channel",
                auto_download=i != 1,
            )
        )
    first = add(db)
    pending = add(db, "Waiting", status="queued")
    db.link_source_video(sources[0], first, 1)
    db.link_source_video(sources[0], pending, 2)
    db.mark_source_checked(sources[2], "error")
    with TestClient(app) as client:
        path = "/api/sources"
        assert client.patch(f"{path}/{sources[3]}", json={"enabled": False}).is_success

        def page(**params):
            return client.get(path, params={"paginated": True, **params}).json()

        assert page(q="Coast", limit=1)["total"] == 2
        item = page(q="Coast", limit=1, offset=1)["items"][0]
        assert item["cover"]["id"] == first
        assert item["available_count"] == 1 and item["video_count"] == 2
        assert "metadata_json" not in item
        assert page(q="demo-1", mode="manual")["total"] == 1
        assert page(q="SOMEBODY")["total"] == 1
        assert page(mode="paused")["items"][0]["id"] == sources[3]
        assert page(mode="auto")["total"] == 2
        assert page(mode="auto", status="error")["total"] == 1
        assert page(q="%")["total"] == 0
        assert client.get(path, params={"mode": "bad"}).status_code == 422


def test_collection_order_candidates_and_cover(config):
    app = create_app(config)
    db = app.state.database
    a, b, c, d = (add(db, name) for name in ("One", "Two", "Three", "Four"))
    add(db, "Missing", status="failed")
    with TestClient(app) as client:
        groups = "/api/collections"
        group = client.post(
            groups,
            json={"name": "Waves", "description": " A series ", "video_ids": [c, a, c]},
        ).json()["id"]
        path = f"{groups}/{group}/videos"
        videos = f"/api/videos?collection_id={group}&status=available&sort=collection"

        def order():
            return [item["id"] for item in client.get(videos).json()]

        assert order() == [c, a]
        page = client.get(
            f"/api/videos?exclude_collection_id={group}&status=available&paginated=true&limit=1"
        ).json()
        assert page["total"] == 2 and page["items"][0]["id"] in (b, d)
        assert client.put(
            path, json={"action": "add", "video_ids": [a, b, d]}
        ).is_success
        assert order() == [c, a, b, d]
        assert client.patch(f"{path}/{d}", json={"position": 1}).is_success
        assert client.patch(f"{path}/{c}", json={"position": 4}).is_success
        assert order() == [d, a, b, c]
        assert client.patch(f"{groups}/{group}", json={"name": "Waves II"}).is_success
        meta = client.get(groups).json()[0]
        assert meta["description"] == "A series"
        assert [cover["id"] for cover in meta["covers"]] == [d, a, b]
        assert client.patch(f"{path}/{a}", json={"position": 0}).status_code == 422
        assert client.patch(f"{path}/{a}", json={"position": 5}).status_code == 404
        assert client.put(path, json={"action": "remove", "video_ids": [a]}).is_success
        assert client.patch(f"{path}/{a}", json={"position": 1}).status_code == 404
        assert client.patch(f"{path}/{b}", json={"position": 1}).is_success
        assert order() == [b, d, c]
        with db.connect() as conn:
            conn.execute("UPDATE videos SET status='failed' WHERE id=?", (d,))
        assert client.patch(f"{path}/{c}", json={"position": 1}).is_success
        assert order() == [c, b]
        assert client.get(videos + "&limit=1&offset=1").json()[0]["id"] == b
        assert [item["id"] for item in client.get(videos + "&q=Three").json()] == [c]


def test_quick_search_includes_playable_destinations_only(config):
    app = create_app(config)
    db = app.state.database
    creator = db.upsert_creator(
        name="Field Journal", extractor="demo", external_id="field"
    )
    item = db.upsert_video(
        title="Field Day",
        extractor="demo",
        media_id="1",
        creator_id=creator,
        creator_name="Field Journal",
        source_url=None,
        status="available",
        raw_metadata={"tags": ["Field recording"]},
        metadata_path="/private/metadata.json",
        file_path="/private/video.mp4",
    )[0]
    add(db, "Field Queued", status="queued", raw_metadata={"tags": ["Private field"]})
    db.save_collection(name="Field Notes", video_ids=[item])
    with TestClient(app) as client:
        client.put(
            f"/api/videos/{item}/notes", json={"synopsis": "", "tags": ["Field study"]}
        )
        matches = client.get("/api/search?q=field").json()
        assert [x["id"] for x in matches["videos"]] == [item]
        assert [x["name"] for x in matches["creators"]] == ["Field Journal"]
        assert [x["name"] for x in matches["collections"]] == ["Field Notes"]
        assert [x["name"] for x in matches["tags"]] == [
            "Field recording",
            "Field study",
        ]
        assert "/private" not in str(matches)
        assert not any(client.get("/api/search?q=%25").json().values())
        assert client.get("/api/search?q=%00").status_code == 422


def test_custom_cover_is_reversible_and_private_paths_stay_private(config, monkeypatch):
    app = create_app(config)
    db = app.state.database
    folder = config.library_dir
    path = folder / "test.mp4"
    source = folder / "test.jpg"
    path.write_bytes(b"fixture video")
    source.write_bytes(b"original art")
    item = add(db, file_path=str(path), thumbnail_path=str(source), duration_seconds=10)
    original = db.get_video(item)
    base = f"/api/videos/{item}"
    frame = b"\xff\xd8new frame\xff\xd9"
    with TestClient(app) as client:
        assert client.put(f"{base}/poster", json={"position_ms": -1}).status_code == 422
        outside = config.data_dir / "outside.mp4"
        outside.write_bytes(b"private")
        missing = add(db, name="Outside", file_path=str(outside))
        result = client.put(f"/api/videos/{missing}/poster", json={"position_ms": 1000})
        assert result.status_code == 422 and str(outside) not in result.text
        monkeypatch.setattr(app.state.service, "poster_frame", lambda video, ms: frame)
        version = client.put(f"{base}/poster", json={"position_ms": 1500}).json()[
            "thumbnail_version"
        ]
        assert version > original["thumbnail_version"]
        assert client.get(f"{base}/details").json()["video"]["poster_ms"] == 1500
        thumb = client.get(f"{base}/thumbnail?v=0")
        assert (
            thumb.content == frame and thumb.headers["x-thumbnail-storage"] == "catalog"
        )
        assert "new frame" not in client.get(base).text
        assert source.read_bytes() == b"original art"
        with pytest.raises(LookupError):
            db.set_poster(original, b"stale edit", 2000)
        assert client.delete(f"{base}/poster").json()["thumbnail_version"] > version
        assert client.get(f"{base}/thumbnail").content == b"original art"
        assert db.poster(item) is None
        assert client.put(f"{base}/poster", json={"position_ms": 1234}).is_success
        db.mark_video_ignored(item)
        assert db.poster(item) is None


def test_library_report_filters_and_saved_rules_match(config):
    app = create_app(config)
    db = app.state.database
    with TestClient(app) as client:
        assert client.get("/api/library/report").json()["available"] == 0
        ready = add(
            db,
            duration_seconds=42,
            raw_metadata={"tags": ["Sample"]},
            file_size_bytes=90,
        )
        missing = add(db, "Missing")
        add(db, "Unavailable", status="failed")
        db.save_collection(name="Test", video_ids=[ready])
        db.save_playback("local", ready, watched=True)
        db.set_poster(db.get_video(ready), b"chosen")
        client.put(
            f"/api/videos/{ready}/notes", json={"synopsis": "A story.", "tags": []}
        )
        report = client.get("/api/library/report").json()
        assert report["available"] == 2 and report["watched"] == 1
        assert report["known_sizes"] == 1 and report["bytes"] == 90
        assert report["duration_seconds"] == 42
        for key in (
            "unfiled",
            "untagged",
            "missing_cover",
            "missing_length",
            "missing_summary",
        ):
            page = client.get(
                f"/api/videos?status=available&curation={key}&paginated=true"
            ).json()
            assert report[key] == page["total"] == 1
            assert page["items"][0]["id"] == missing
        assert client.post(
            "/api/shelves",
            json={
                "name": "Needs details",
                "filters": {"curation": "missing_length"},
                "pinned": True,
            },
        ).is_success
        assert (
            client.get("/api/shelves?home=true").json()[0]["items"][0]["id"] == missing
        )
        assert client.get("/api/videos?curation=other").status_code == 422


def test_transfer_history_filters_and_source_title_search(config):
    app = create_app(config)
    db = app.state.database
    first = add(db, "First")
    second = add(db, "Second")
    db.set_display_title(second, "Coast road")
    done = db.create_job("download_video", video_id=second)
    db.update_job(done, status="completed", progress=1.0)
    db.create_job("download_video", video_id=first)
    with TestClient(app) as client:
        url = "/api/jobs?kind=download_video&paginated=true"
        assert client.get(url + "&status=active").json()["total"] == 1
        assert client.get(url + "&status=active&q=Coast").json()["total"] == 0
        for query in ("second", "coast"):
            page = client.get(url + "&status=completed&q=" + query).json()
            assert page["total"] == 1
            assert page["items"][0]["video_title"] == "Coast road"
            assert page["status_counts"]["queued"] == 1
            assert "payload_json" not in page["items"][0]


def test_custom_overview_is_bounded_and_only_selects_visible_shelves(
    config, monkeypatch
):
    app = create_app(config)
    db = app.state.database
    add(db, "Queued", status="queued")
    for n in range(14):
        video = add(db, f"Lake {n}", file_path=f"/private/mount/{n}.mp4")
        db.save_collection(name=f"Collection {n}", video_ids=[video])
    with TestClient(app) as client:
        standard = client.get("/api/home")
        assert "private/mount" not in standard.text
        assert "Queued" not in standard.text
        detail = standard.json()
        assert len(detail["recent"]) == 12
        assert len(detail["collections"]) == 12
        assert detail["layout"]["featured"] is True
        assert detail["layout"]["shelves"][0] == "continue"
        for invalid in (
            {"shelves": ["recent", "recent"]},
            {"shelves": ["unknown"]},
            {"viewer": "somebody-else"},
        ):
            assert client.put("/api/home/layout", json=invalid).status_code == 422

        layout = {
            "shelves": ["later", "favorites"],
            "featured": False,
            "activity": False,
        }
        assert client.put("/api/home/layout", json=layout).json() == layout
        assert client.put(
            "/api/watch-later", json={"video_ids": [video], "saved": True}
        ).is_success
        calls = []
        list_videos = db.list_videos

        def track(**kwargs):
            calls.append(kwargs)
            return list_videos(**kwargs)

        monkeypatch.setattr(db, "list_videos", track)
        custom = client.get("/api/home").json()
        assert custom["layout"] == layout
        assert custom["collections"] == []
        assert custom["later"][0]["id"] == video
        assert len(custom["recent"]) == 1
        assert len(calls) == 3
        assert client.put("/api/home/layout", json={}).json() == detail["layout"]


def test_inbox_queues_once_and_respects_membership_and_atomicity(config):
    app = create_app(config)
    db = app.state.database

    def discovery(name, source=None, status="discovered"):
        video, _ = db.upsert_video(
            extractor="demo",
            media_id=name,
            creator_id=None,
            creator_name="Maker",
            title=name,
            source_url=f"https://example.org/{name}",
            status=status,
        )
        if source:
            db.link_source_video(source, video, None)
        return video

    standard = db.upsert_source(
        url="https://example.org/base",
        title="Base",
        kind="channel",
        creator_id=None,
        auto_download=False,
    )
    disabled = db.upsert_source(
        url="https://example.org/extra",
        title="Extra",
        kind="playlist",
        creator_id=None,
        auto_download=False,
        plugin_id="unavailable",
    )
    blocked = discovery("not-enabled", disabled)
    ignored = discovery("ignored", status="ignored")
    finished = discovery("already-downloaded", status="available")
    retry = discovery("retry", standard, status="failed")
    other = discovery("another", standard)
    db.link_source_video(disabled, other, None)
    standalone = discovery("retained")
    with TestClient(app) as client:

        def queue(*ids):
            return client.post("/api/videos/bulk-download", json={"video_ids": ids})

        def preview(*ids):
            return client.post("/api/videos/download-preview", json={"video_ids": ids})

        for invalid in [(), (0,), (1 << 64,), (retry,) * 501]:
            assert queue(*invalid).status_code == 422
            assert preview(*invalid).status_code == 422
        requested = [other, retry, blocked, finished, ignored, 2398047, standalone]
        review = preview(*requested, retry).json()
        assert [item["id"] for item in review] == requested
        assert [item["state"] for item in review] == [
            "ready", "ready", "disabled", "downloaded", "unavailable", "missing", "ready"
        ]
        assert review[1] == {
            "id": retry, "state": "ready", "title": "retry",
            "creator_name": None, "duration_seconds": None,
        }
        assert queue(retry, 2398047).status_code == 404
        for invalid in [blocked, ignored, finished]:
            assert queue(retry, invalid).status_code == 409
        assert db.list_jobs() == []
        assert db.get_video(retry)["status"] == "failed"
        assert db.get_video(ignored)["status"] == "ignored"

        db.create_job("download_video", source_id=standard, video_id=other)
        assert preview(other).json()[0]["state"] == "active"
        response = queue(other, retry, retry, standalone)
        assert response.status_code == 202
        assert response.json() == {"queued": 2, "already_active": 1}
        assert queue(retry, standalone).json() == {"queued": 0, "already_active": 2}
        jobs = db.list_jobs()
        assert len(jobs) == 3
        assert {job["video_id"]: job["source_id"] for job in jobs} == {
            retry: standard,
            other: standard,
            standalone: None,
        }
        assert all(
            db.get_video(i)["status"] == "queued" for i in [other, retry, standalone]
        )


def test_file_formats_are_indexed_live_filters_without_disclosing_paths(config):
    app = create_app(config)
    db = app.state.database
    kinds = ["FLAC", "m4a", "MP3", "mkv", "mp4", "WebM", "ts"]
    ids = [
        add(db, f"Item {i}", file_path=f"/private/place/{i}.{suffix}")
        for i, suffix in enumerate(kinds)
    ]
    other = add(db, "Old format", file_path="/some/private/old.private")
    with TestClient(app) as client:
        url = "/api/videos?status=available&paginated=true&file_format="
        for suffix, key in zip(kinds, ids):
            response = client.get(url + suffix.lower())
            assert "private" not in response.text
            assert response.json()["total"] == 1
            (video,) = response.json()["items"]
            assert video["id"] == key and video["media_format"] == suffix.lower()
        assert client.get(url + "bad").status_code == 422
        assert client.get(url + "audio").json()["total"] == 3
        assert client.get(url + "video").json()["total"] == 4
        assert client.get(f"/api/videos/{other}").json()["media_format"] is None
        assert (
            client.post(
                "/api/shelves",
                json={
                    "name": "Listening",
                    "filters": {"format": "audio"},
                    "pinned": True,
                },
            ).status_code
            == 201
        )
        with db.connect() as conn:
            conn.execute(
                "UPDATE videos SET file_path='movie.mp4' WHERE id=?", (ids[0],)
            )
        shelf = client.get("/api/shelves?home=true").json()[0]
        assert {item["id"] for item in shelf["items"]} == set(ids[1:3])
        assert all(item["audio_format"] for item in shelf["items"])
        assert client.get(url + "mp4").json()["total"] == 2


def test_bulk_curation_applies_atomically_and_only_to_the_right_viewer(config):
    app = create_app(config)
    db = app.state.database
    one = add(db, "One")
    two = add(db, "Two")
    pending = add(db, "Pending", status="queued")
    db.save_playback("local", one, position=5, duration=12)
    db.save_playback("another", one, position=8, duration=12)
    with TestClient(app) as client:
        url = "/api/library/selection"

        def change(action, ids=None):
            return client.put(
                url, json={"video_ids": ids or [one, two], "action": action}
            )

        assert change("favorite", [one, pending]).status_code == 404
        assert change("invalid").status_code == 422
        assert change("watched", [one] * 501).status_code == 422
        assert not db.get_video(one)["favorite"]
        assert change("favorite", [one, two, one]).json()["count"] == 2
        assert db.count_videos(favorite=True) == 2
        assert change("watched").is_success
        assert db.count_videos(viewer="local", watch_state="watched") == 2
        assert db.get_video(one, viewer="another")["position_seconds"] == 8
        assert change("unplayed", [one, pending]).status_code == 404
        assert db.count_videos(viewer="local", watch_state="watched") == 2
        assert change("unplayed").is_success
        assert not db.count_videos(viewer="local", watch_state="history")
        assert change("unfavorite").is_success
        assert db.count_videos(favorite=True) == 0
