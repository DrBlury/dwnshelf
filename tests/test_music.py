"""Integration checks for the audio-only library, its queues and catalog edits."""

import json

from fastapi.testclient import TestClient

from dwnshelf.library import LibraryIndexer
from dwnshelf.main import create_app


def add(db, title, *, ext="flac", seconds=120, creator=None, cover=False, status="available", **tags):
    creator_id = db.upsert_creator(name=creator) if creator else None
    return db.upsert_video(
        extractor="local",
        media_id=title,
        source_url=None,
        title=title,
        creator_id=creator_id,
        creator_name=creator,
        duration_seconds=seconds,
        status=status,
        file_path=f"/private/{title}.{ext}",
        thumbnail_path="/private/cover.jpg" if cover else None,
        raw_metadata={"internal": "private", **tags},
    )[0]


def tracks(client, **params):
    response = client.get("/api/music/tracks", params=params)
    assert response.status_code == 200, response.text
    page = response.json()
    # Every collection, sort and search used below also exercises the queue route.
    order = client.get("/api/music/order", params={
        key: value for key, value in params.items() if key not in {"limit", "offset"}
    }).json()["ids"]
    start = params.get("offset", 0)
    assert ids(page) == order[start:start + params.get("limit", 50)]
    assert len(order) == page["total"]
    return page


def ids(page):
    return [song["id"] for song in page["items"]]


def test_music_groups_compile_only_playable_songs_and_preserve_full_counts(config, database):
    release = dict(album="One Day", album_artist="Festival", date="2024")
    end = add(database, "Evening", artist="Áine", disc_number=2, track_number=1, **release)
    noon = add(database, "Noon", artist="Leon", track_number=2, cover=True, **release)
    dawn = add(database, "Dawn", artist="ÁINE", track_number=1, creator="Channel", **release)
    single = add(database, "Standalone", ext="MP3", creator="Leon", seconds=None)
    add(database, "Film", ext="mp4", artist="Another", **release)
    add(database, "Upcoming", status="queued", artist="Other", **release)
    database.set_display_title(dawn, "Sunrise")
    with TestClient(create_app(config)) as client:
        assert client.get("/api/music/summary").json() == {
            "tracks": 4, "albums": 1, "artists": 2, "liked": 0, "duration_seconds": 360,
        }
        albums = client.get("/api/music/albums?q=Sunrise").json()
        assert albums["total"] == 1
        [album] = albums["items"]
        assert album == {
            "id": album["id"], "title": "One Day", "artist": "Festival", "year": 2024,
            "count": 3, "duration_seconds": 360, "cover_id": noon, "thumbnail_version": 1,
        }
        [artist] = client.get("/api/music/artists?q=noon").json()["items"]
        assert artist == {
            "name": "Leon", "count": 2, "duration_seconds": 120, "cover_id": noon,
            "thumbnail_version": 1,
        }
        page = tracks(client, view="album", album=album["id"])
        assert ids(page) == [dawn, noon, end]
        assert page["items"][0]["artist"] == "ÁINE"
        assert page["items"][0]["album_artist"] == "Festival"
        assert page["items"][0]["title"] == "Sunrise"
        assert page["items"][0]["creator_name"] == "Channel"
        assert page["items"][0]["edited"] is True
        assert "private" not in json.dumps(page)
        assert ids(tracks(client, view="artist", artist="a\u0301ine")) == [dawn, end]
        assert ids(tracks(client, q="Dawn")) == [dawn]
        assert ids(tracks(client, q="Festival", sort="album")) == [dawn, noon, end]
        single_page = tracks(client, q="Standalone")
        assert ids(single_page) == [single]
        assert single_page["items"][0]["album_id"] is None
        assert single_page["items"][0]["audio_format"] is True
        assert single_page["items"][0]["artist"] == "Leon"
        for group, total in (("artists", 2), ("albums", 1)):
            assert client.get(f"/api/music/{group}?offset=9").json() == {"items": [], "total": total}


def test_music_likes_recent_and_playlists_are_viewer_scoped(config, database):
    first = add(database, "April", seconds=30)
    second = add(database, "Bloom", seconds=45)
    third = add(database, "C", seconds=60)
    video = add(database, "Video", ext="mp4")
    with database.connect() as conn:
        conn.executemany("INSERT INTO music_likes VALUES(?,?,?)", [
            ("local", first, "2024-01-01"), ("local", second, "2024-02-01"),
            ("other", third, "2024-04-01"), ("local", video, "2024-04-01"),
        ])
        conn.executemany(
            "INSERT INTO music_playlists(id,viewer,name,updated_at) VALUES(?,?,'List','now')",
            [(1, "other"), (2, "local")],
        )
        conn.executemany(
            "INSERT INTO music_playlist_tracks(playlist_id,video_id,position) VALUES(?,?,?)",
            [(1, first, 1), (2, second, 1), (2, video, 2), (2, first, 3)],
        )
    database.save_playback("local", third, watched=True)
    database.save_playback("local", first, position=5)
    database.save_playback("other", second, position=12)
    database.save_playback("local", video, position=1)
    with TestClient(create_app(config)) as client:
        assert client.get("/api/music/summary").json()["liked"] == 2
        liked = tracks(client, view="liked")
        assert ids(liked) == [second, first]
        assert liked["duration_seconds"] == 75
        assert liked["items"][0]["position_seconds"] is None
        assert liked["items"][0]["liked"] is True
        assert ids(tracks(client, view="liked", sort="title")) == [first, second]
        recent = tracks(client, view="recent")
        assert ids(recent) == [first, third]
        assert recent["items"][0]["position_seconds"] == 5
        assert recent["items"][1]["liked"] is False
        assert recent["items"][1]["watched"] == 1
        assert client.get("/api/music/tracks?view=playlist&playlist=1&viewer=other").status_code == 404
        assert client.get("/api/music/order?view=playlist&playlist=1&viewer=other").status_code == 404
        assert ids(tracks(client, view="playlist", playlist=2)) == [second, first]
        page = tracks(client, view="playlist", playlist=2, limit=1, offset=1)
        assert page["total"] == 2 and page["duration_seconds"] == 75
        assert ids(page) == [first] and page["items"][0]["playlist_position"] == 2
        found = tracks(client, view="playlist", playlist=2, q="apr", sort="title")
        assert ids(found) == [first] and found["items"][0]["playlist_position"] == 2


def test_music_ordering_and_paging_over_a_full_queue(config, database):
    with database.connect() as conn:
        conn.executemany(
            """INSERT INTO videos(title,file_path,status,duration_seconds)
               VALUES('Untitled',?,'available',?)""",
            [(f"{i}.ogg", i) for i in range(1, 504)],
        )
    with TestClient(create_app(config)) as client:
        page = tracks(client, limit=500)
        tail = tracks(client, limit=500, offset=500)
        assert page["total"] == tail["total"] == 503
        assert ids(page) + ids(tail) == list(range(1, 504))
        assert page["items"][0]["artist"] == "Unknown artist"
        for key in ("duration", "newest"):
            assert ids(tracks(client, sort=key, limit=2)) == [503, 502]
        assert ids(tracks(client, sort="artist", limit=2)) == [1, 2]
        resolved = client.post("/api/music/resolve", json={"video_ids": ids(page)[::-1]})
        assert resolved.json() == page["items"][::-1]
        assert tracks(client, offset=900) == {
            "total": 503, "duration_seconds": sum(range(1, 504)), "items": [],
        }
        for args in ("limit=501", "offset=-1", "view=playlist", "view=album", "view=artist&artist=%20",
                     "view=album&album=wrong", "sort=random", "view=invalid", "q=%00"):
            assert client.get("/api/music/tracks?" + args).status_code == 422


def test_queue_resolves_current_public_songs_in_requested_order(config, database):
    a = add(database, "First")
    b = add(database, "Second")
    c = add(database, "Third")
    video = add(database, "Film", ext="mp4")
    path = "/api/music/resolve"
    with TestClient(create_app(config)) as client:
        assert client.get("/api/music/order?view=artist").status_code == 422
        before = client.get("/api/music/order?sort=title").json()["ids"]
        assert before == [a, b, c]
        database.mark_video_ignored(b)
        database.save_playback("local", c, position=23)
        database.save_playback("other", a, position=5)
        with database.connect() as conn:
            conn.executemany("INSERT INTO music_likes VALUES(?,?,'now')", [("other", a), ("local", c)])
        client.put(f"/api/music/tracks/{c}/metadata", json={"artist": "New", "title": "Changed"})
        response = client.post(path, json={"video_ids": [video, *before[::-1], 999, c]})
        first, second = response.json()
        assert first["id"] == c and first["title"] == "Changed" and first["edited"]
        assert first["liked"] is True and first["position_seconds"] == 23
        assert second["id"] == a and second["liked"] is False and second["position_seconds"] is None
        assert "private" not in response.text and "viewer" not in response.text
        assert client.post(path, json={"video_ids": []}).json() == []
        for values in ([0], [True], ["1"], [2**63], [a] * 501):
            assert client.post(path, json={"video_ids": values}).status_code == 422


def test_music_edits_survive_rescans_and_reset_to_latest_tags(config, database, monkeypatch):
    folder = config.library_dir
    media = folder / "demo.flac"
    media.write_bytes(b"fixture")
    sidecar = media.with_suffix(".info.json")
    sidecar.write_text(json.dumps({"title": "Scan", "artist": "Original", "album": "Archive"}))
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {})
    scanner = LibraryIndexer(database, folder)
    scanner.scan()
    [video] = database.list_videos()
    other = add(database, "Disc one", album="Live", artist="Guest", album_artist="Club")
    video_id = video["id"]
    path = f"/api/music/tracks/{video_id}/metadata"
    body = {"title": "New title", "artist": "Band", "album_title": "Live", "album_artist": "Club",
            "disc": 2, "track": 7, "year": 2005}
    with TestClient(create_app(config)) as client:
        edited = client.put(path, json=body).json()
        assert {k: edited[k] for k in body} == body
        assert edited["edited"] and edited["original_title"] == "Scan"
        assert client.get(f"/api/videos/{video_id}").json()["title"] == "New title"
        assert json.loads(sidecar.read_text())["title"] == "Scan"
        assert media.read_bytes() == b"fixture"
        sidecar.write_text(json.dumps({"title": "Revised", "artist": "New scan", "album": "Master"}))
        scanner.scan()
        database.initialize()
        assert ids(tracks(client, view="album", album=edited["album_id"])) == [other, video_id]
        [song] = tracks(client, q="Band")["items"]
        assert {k: song[k] for k in body} == body and song["edited"]
        assert song["original_title"] == "Revised"
        assert client.get("/api/music/albums").json()["total"] == 1
        single = client.put(path, json={"title": "Solo", "artist": "Band"}).json()
        assert single["album_id"] is None and single["track"] is None
        restored = client.delete(path).json()
        assert restored["edited"] is False and restored["title"] == "Revised"
        assert restored["artist"] == "New scan" and restored["album_title"] == "Master"
        assert client.get("/api/music/albums").json()["total"] == 2
        assert media.read_bytes() == b"fixture"


def test_invalid_music_edits_do_not_change_catalog(config, database):
    song = add(database, "Song")
    video = add(database, "Movie", ext="mp4")
    path = f"/api/music/tracks/{song}/metadata"
    body = {"title": "Updated", "artist": "Artist"}
    with TestClient(create_app(config)) as client:
        for field in ({"title": " "}, {"artist": " "}, {"disc": 0}, {"track": True}, {"track": 100000},
                      {"year": 3000}, {"album_title": "x" * 201}, {"file_path": "ignored"}):
            assert client.put(path, json={**body, **field}).status_code == 422
        assert tracks(client)["items"][0]["title"] == "Song"
        for key in (video, 999):
            invalid = f"/api/music/tracks/{key}/metadata"
            assert client.put(invalid, json=body).status_code == 404
            assert client.delete(invalid).status_code == 404


def test_music_overrides_upgrade_preserves_music_library(database):
    song = add(database, "A")
    with database.connect() as conn:
        conn.execute("INSERT INTO music_likes VALUES('local',?,'now')", (song,))
        conn.execute("DROP TABLE music_overrides")
        conn.execute("DELETE FROM schema_migrations WHERE version=25")
    database.initialize()
    database.initialize()
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=25").fetchone()[0] == 1
        assert conn.execute("SELECT video_id FROM music_likes").fetchone()[0] == song
        assert conn.execute("SELECT COUNT(*) FROM music_overrides").fetchone()[0] == 0
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
