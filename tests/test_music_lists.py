from fastapi.testclient import TestClient
from test_auth import FakeOidcClient, oidc_config

from dwnshelf.main import create_app

LISTS = "/api/music/playlists"
LIKES = "/api/music/likes"
TRACKS = "/api/music/tracks"


def audio(db, title, *, suffix="flac", status="available", duration=90):
    return db.upsert_video(
        title=title, extractor="local", media_id=title, source_url=None,
        creator_id=None, creator_name=None, status=status, duration_seconds=duration,
        file_path=f"/private-files/{title}.{suffix}",
    )[0]


def test_music_lists_persist_and_follow_the_playable_order(config):
    app = create_app(config)
    db = app.state.database
    a = audio(db, "A", suffix="MP3", duration=45.5)
    b = audio(db, "B", duration=None)
    c = audio(db, "C")
    d = audio(db, "D")
    with TestClient(app) as client:
        response = client.post(LISTS, json={"name": "  Dusk ", "video_ids": [b, a, b]})
        assert response.status_code == 201
        created = response.json()
        assert created["count"] == 2 and created["duration_seconds"] == 45.5
        assert created["name"] == "Dusk" and created["cover_id"] == b
        assert "viewer" not in created and "private-files" not in response.text
        playlist_id = created["id"]
        path = f"{LISTS}/{playlist_id}"
        songs = path + "/tracks"
        view = f"{TRACKS}?view=playlist&playlist={playlist_id}"

        def ordered():
            return [item["id"] for item in client.get(view).json()["items"]]

        assert client.post(LISTS, json={"name": "dusk"}).status_code == 409
        empty = client.post(LISTS, json={"name": "Day"}).json()
        assert empty["count"] == 0 and empty["cover_id"] is None
        assert client.patch(path, json={"name": "DAY"}).status_code == 409
        assert client.patch(path, json={"description": " Notes "}).json()["name"] == "Dusk"
        assert client.patch(path, json={"name": "Evening"}).json()["description"] == "Notes"
        assert client.post(songs, json={"video_ids": [a, c, b, d, d]}).json()["count"] == 4
        assert ordered() == [b, a, c, d]
        assert client.put(f"{songs}/{d}", json={"position": 1}).json()["cover_id"] == d
        assert ordered() == [d, b, a, c]
        db.mark_video_ignored(b)
        assert client.put(f"{songs}/{c}", json={"position": 4}).status_code == 404
        assert client.put(f"{songs}/{d}", json={"position": 3}).json()["cover_id"] == a
        assert ordered() == [a, c, d]
        assert client.delete(f"{songs}/{c}").json()["count"] == 2
        assert client.delete(f"{songs}/{c}").status_code == 404
        assert client.get(LISTS).json()[0]["id"] == playlist_id
        for _ in range(2):
            assert client.put(f"{LIKES}/{a}", json={"liked": True}).json() == {"liked": True}
    with TestClient(create_app(config)) as client:
        assert client.get(LISTS).json()[0]["duration_seconds"] == 135.5
        assert [item["id"] for item in client.get(view).json()["items"]] == [a, d]
        assert client.delete(path).json() == {"deleted": True}
        assert client.delete(path).status_code == 404
        assert client.get(view).status_code == 404
        liked = f"{TRACKS}?view=liked"
        assert [item["id"] for item in client.get(liked).json()["items"]] == [a]
        assert client.put(f"{LIKES}/{a}", json={"liked": False}).json() == {"liked": False}
        assert client.get(liked).json()["total"] == 0
    assert db.get_video(a)["status"] == "available" and not db.get_video(a)["favorite"]
    assert db.list_collections() == []


def test_music_only_accepts_local_audio_and_rolls_back_invalid_batches(config):
    app = create_app(config)
    db = app.state.database
    first = audio(db, "Track")
    second = audio(db, "Other")
    movie = audio(db, "Movie", suffix="mp4")
    pending = audio(db, "Pending", status="discovered")
    with TestClient(app) as client:
        for bad in [{"name": " "}, {"name": "A", "viewer": "other"},
                    {"name": "A", "video_ids": [first] * 501}]:
            assert client.post(LISTS, json=bad).status_code == 422
        playlist = client.post(LISTS, json={"name": "Safe", "video_ids": [first]}).json()
        path = f"{LISTS}/{playlist['id']}"
        assert client.patch(path, json={}).status_code == 422
        assert client.put(f"{path}/tracks/{first}", json={"position": 0}).status_code == 422
        assert client.put(f"{LIKES}/{first}", json={"liked": "yes"}).status_code == 422
        for invalid in [movie, pending, 9928]:
            body = {"video_ids": [second, invalid]}
            assert client.post(LISTS, json={**body, "name": "Invalid"}).status_code == 404
            assert client.post(path + "/tracks", json=body).status_code == 404
            assert client.put(f"{LIKES}/{invalid}", json={"liked": True}).status_code == 404
            assert client.get(LISTS).json() == [playlist]


def test_music_lists_are_private_to_the_signed_in_subject(config):
    app = create_app(oidc_config(config))
    a, b = [audio(app.state.database, title) for title in ("One", "Two")]
    with TestClient(app, follow_redirects=False) as client:
        def login(subject):
            app.state.oidc_client = FakeOidcClient(
                {"sub": subject, "email": "owner@example.com", "email_verified": True},
            )
            client.get("/auth/login")
            client.get("/auth/callback")

        assert client.get(LISTS).status_code == 401
        login("first")
        personal = client.post(LISTS, json={"name": "Songs", "video_ids": [a]}).json()
        assert client.put(f"{LIKES}/{a}", json={"liked": True}).is_success
        path = f"{LISTS}/{personal['id']}"
        login("second")
        assert client.get(LISTS).json() == []
        assert client.get(f"{TRACKS}?view=liked").json()["total"] == 0
        assert client.get(f"{TRACKS}?view=playlist&playlist={personal['id']}").status_code == 404
        assert client.patch(path, json={"name": "Renamed"}).status_code == 404
        assert client.post(path + "/tracks", json={"video_ids": [b]}).status_code == 404
        assert client.delete(f"{path}/tracks/{a}").status_code == 404
        assert client.put(f"{path}/tracks/{a}", json={"position": 1}).status_code == 404
        assert client.delete(path).status_code == 404
        assert client.post(LISTS, json={"name": "Songs"}).status_code == 201
        assert client.put(f"{LIKES}/{a}", json={"liked": False}).is_success
        login("first")
        assert client.get(LISTS).json() == [personal]
        assert client.get(f"{TRACKS}?view=liked").json()["total"] == 1


def test_music_migration_preserves_existing_catalog(database):
    key = audio(database, "Untitled")
    database.save_collection(name="Shared", video_ids=[key])
    with database.connect() as conn:
        conn.executescript("""
            DROP TABLE music_playlist_tracks;
            DROP TABLE music_playlists;
            DROP TABLE music_likes;
            DELETE FROM schema_migrations WHERE version=24;
        """)
    database.initialize()
    database.initialize()
    with database.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=24").fetchone()[0] == 1
        assert not conn.execute("SELECT * FROM music_likes").fetchall()
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert database.list_collections()[0]["video_count"] == 1
