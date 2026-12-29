"""One explicit listening handoff per viewer, including repeated songs."""

from fastapi.testclient import TestClient

from dwnshelf.main import create_app

PATH = "/api/music/resume"
POSITION = {"revision": "a" * 32, "index": 1, "seconds": 2.5, "shuffle": True, "repeat": "all"}


def song(db, title, ext="flac"):
    return db.upsert_video(
        title=title, extractor="test", media_id=title, source_url=None,
        creator_id=None, creator_name=None, status="available", duration_seconds=30,
        file_path=f"/private-files/{title}.{ext}",
    )[0]


def test_music_resume_skips_missing_songs_and_uses_live_metadata(config, database):
    first = song(database, "First")
    second = song(database, "Second")
    third = song(database, "Third")
    ids = [first, second, third, first]
    with TestClient(create_app(config)) as client:
        assert client.get(PATH).json() is None
        assert client.put(PATH, json={**POSITION, "video_ids": ids}).json() == {"saved": True}
        database.set_display_title(second, "Corrected")
        row = client.get(PATH).json()
        assert "video_ids" not in row
        assert row == {**POSITION, "count": 4, "title": "Corrected", "thumbnail_version": 0, "id": second}
        assert client.get(PATH, params={"full": True}).json() == {**row, "video_ids": ids}
        with database.connect() as conn:
            conn.execute("DELETE FROM videos WHERE id=?", (second,))
        row = client.get(PATH).json()
        assert (row["index"], row["id"], row["seconds"]) == (2, third, 0)
        assert client.patch(PATH, json={**POSITION, "index": 3, "seconds": 9}).json()["saved"]
        assert client.get(PATH).json()["seconds"] == 9
        with database.connect() as conn:
            conn.execute("DELETE FROM videos WHERE id=?", (first,))
        assert client.get(PATH).json()["id"] == third
        with database.connect() as conn:
            conn.execute("DELETE FROM videos WHERE id=?", (third,))
        assert client.get(PATH).json() is None


def test_music_resume_rejects_stale_positions_and_scopes_deletion(config, database):
    ids = [song(database, "Opening"), song(database, "Main")]
    with TestClient(create_app(config)) as client:
        client.put(PATH, json={**POSITION, "video_ids": ids}).raise_for_status()
        with database.connect() as conn:
            conn.execute("UPDATE music_resume SET viewer='other'")
        assert client.get(PATH).json() is None
        assert not client.patch(PATH, json=POSITION).json()["saved"]
        assert not client.delete(PATH, params={"revision": POSITION["revision"]}).json()["deleted"]
        revision = "f" * 32
        client.put(PATH, json={**POSITION, "revision": revision, "video_ids": ids}).raise_for_status()
        assert not client.patch(PATH, json=POSITION).json()["saved"]
        assert not client.patch(PATH, json={**POSITION, "revision": revision, "index": 2}).json()["saved"]
        assert not client.delete(PATH, params={"revision": POSITION["revision"]}).json()["deleted"]
        assert client.get(PATH).json()["revision"] == revision
        assert client.delete(PATH, params={"revision": revision}).json()["deleted"]
        assert client.get(PATH).json() is None
        with database.connect() as conn:
            assert conn.execute("SELECT viewer FROM music_resume").fetchone()[0] == "other"


def test_music_resume_only_accepts_valid_audio_queues(config, database):
    first = song(database, "Song")
    video = song(database, "Clip", "mp4")
    with TestClient(create_app(config)) as client:
        for bad in ({"viewer": "other"}, {"index": 2}, {"seconds": -1}, {"repeat": "yes"},
                    {"video_ids": []}, {"video_ids": [first, True]}, {"shuffle": 1}):
            assert client.put(PATH, json={**POSITION, "video_ids": [first, first], **bad}).status_code == 422
        for other in (video, 999999):
            assert client.put(PATH, json={**POSITION, "video_ids": [first, other]}).status_code == 409
        assert client.get(PATH).json() is None
