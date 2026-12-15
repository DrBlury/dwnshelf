from fastapi.testclient import TestClient

from dwnshelf.main import create_app


def add_video(database, title, *, status="available"):
    return database.upsert_video(
        extractor="demo",
        media_id=title,
        title=title,
        creator_id=None,
        creator_name=None,
        source_url=None,
        status=status,
        duration_seconds=300,
    )[0]


def test_playback_persists_orders_and_resets(config):
    app = create_app(config)
    database = app.state.database
    a, b, c = [add_video(database, name) for name in ("One", "Two", "Three")]
    with TestClient(app) as client:
        for video_id in (b, a):
            assert client.put(
                f"/api/videos/{video_id}/playback",
                json={"position_seconds": 19.5, "duration_seconds": 55},
            ).is_success
        assert client.put(
            f"/api/videos/{c}/playback", json={"watched": True}
        ).is_success

    with TestClient(create_app(config)) as client:
        page = client.get(
            "/api/videos?watch_state=in_progress&sort=played&paginated=true&limit=1"
        ).json()
        assert page["total"] == 2
        (video,) = page["items"]
        assert video["id"] == a and video["position_seconds"] == 19.5
        assert video["playback_duration"] == 55 and "viewer" not in video
        assert client.get(f"/api/videos/{a}").json()["position_seconds"] == 19.5
        assert (
            client.patch(f"/api/videos/{a}", json={"favorite": True}).json()[
                "position_seconds"
            ]
            == 19.5
        )
        assert client.put(
            f"/api/videos/{a}/playback", json={"watched": True}
        ).is_success
        assert (
            client.get("/api/videos?watch_state=watched&paginated=true").json()["total"]
            == 2
        )
        assert client.put(
            f"/api/videos/{a}/playback", json={"watched": False}
        ).is_success
        (fresh,) = client.get("/api/videos?watch_state=unplayed").json()
        assert (
            fresh["id"] == a and fresh["last_played_at"] is None and fresh["favorite"]
        )
        database.mark_video_ignored(b)
        assert not client.get(
            "/api/videos?status=available&watch_state=in_progress"
        ).json()
        assert (
            client.put(f"/api/videos/{b}/playback", json={"watched": True}).status_code
            == 404
        )
        assert client.get("/api/videos?watch_state=other").status_code == 422
        for position in [-1, 21, "NaN", "inf"]:
            assert (
                client.put(
                    f"/api/videos/{a}/playback",
                    json={"position_seconds": position, "duration_seconds": 20},
                ).status_code
                == 422
            )


def test_collections_are_atomic_and_do_not_own_files(config):
    app = create_app(config)
    database = app.state.database
    a, b = [add_video(database, name) for name in ("Lake", "Rail")]
    pending = add_video(database, "Pending", status="queued")
    source = database.upsert_source(
        url="https://example.com/demo",
        kind="channel",
        title="Example",
        creator_id=None,
        auto_download=False,
    )
    database.link_source_video(source, a, 1)
    with TestClient(app) as client:
        path = "/api/collections"
        assert client.post(path, json={"name": "  "}).status_code == 422
        assert (
            client.post(
                path, json={"name": "Incomplete", "video_ids": [a, pending]}
            ).status_code
            == 404
        )
        assert client.get(path).json() == []
        collection_id = client.post(
            path, json={"name": "  Trips ", "video_ids": [a]}
        ).json()["id"]
        assert client.post(path, json={"name": "trips"}).status_code == 409
        item = f"{path}/{collection_id}"
        assert client.patch(item, json={"name": "Travel"}).is_success
        assert client.put(
            f"{item}/videos", json={"action": "add", "video_ids": [a, b, b]}
        ).is_success
        (group,) = client.get(f"{path}?video_id={a}").json()
        assert group["contains_video"] and group["name"] == "Travel"
        assert group["video_count"] == 2 and group["duration_seconds"] == 600
        assert {cover["id"] for cover in group["covers"]} == {a, b}
        query = f"/api/videos?collection_id={collection_id}&paginated=true"
        assert client.get(query).json()["total"] == 2
        filtered = client.get(f"{query}&source_id={source}&q=La").json()
        assert filtered["total"] == 1 and filtered["items"][0]["id"] == a
        assert client.put(
            f"{item}/videos", json={"action": "remove", "video_ids": [a]}
        ).is_success
        assert client.get(query).json()["total"] == 1
        assert not client.get(f"{path}?video_id={a}").json()[0]["contains_video"]
        assert client.delete(item).is_success
        assert client.delete(item).status_code == 404
        assert client.get(path).json() == []
        assert (
            client.get("/api/videos?status=available&paginated=true").json()["total"]
            == 2
        )
        assert not database.list_jobs()


def test_display_title_keeps_source_identity_and_survives_reindex(config):
    app = create_app(config)
    database = app.state.database
    video_id = add_video(database, "Untitled original")
    add_video(database, "Second")
    before = database.get_video(video_id)
    path = f"/api/videos/{video_id}/title"
    with TestClient(app) as client:
        for value in ["  ", "x" * 301]:
            assert client.put(path, json={"title": value}).status_code == 422
        assert client.put(path, json={"title": " My holiday "}).is_success
        assert client.get("/api/videos?sort=title").json()[0]["id"] == video_id
        for query in ["holiday", "My", "original"]:
            result = client.get(
                "/api/videos", params={"q": query, "paginated": True}
            ).json()
            assert result["total"] == 1
            assert result["items"][0]["title"] == "My holiday"
            assert result["items"][0]["original_title"] == "Untitled original"
        assert database.get_video(video_id)["content_key"] == before["content_key"]
        assert database.get_video(video_id)["title"] == before["title"]
        database.upsert_video(
            extractor="demo",
            media_id="Untitled original",
            title="Updated source",
            creator_id=None,
            creator_name=None,
            source_url=None,
        )
        database.initialize()
        assert (
            client.get("/api/videos?q=holiday").json()[0]["original_title"]
            == "Updated source"
        )
        assert client.put(path, json={"title": None}).is_success
        assert not client.get("/api/videos?q=holiday").json()
        assert client.get(f"/api/videos/{video_id}").json()["title"] == "Updated source"
