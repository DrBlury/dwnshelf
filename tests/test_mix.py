from fastapi.testclient import TestClient

from dwnshelf.catalog import Catalog, fit_mix
from dwnshelf.main import create_app


def add(db, title, duration, *, status="available", suffix="mp4"):
    return db.upsert_video(
        title=title, extractor="test", media_id=title, source_url=None,
        creator_id=None, creator_name=None, status=status, duration_seconds=duration,
        file_path=f"/private-files/{title}.{suffix}",
    )[0]


def test_mix_fills_the_budget_without_repeating_or_rounding_down():
    items = [{"duration_seconds": n} for n in (45, 28.5, 30.9, 60)]
    assert fit_mix(items, 60) == items[1:3]
    assert fit_mix(items[:2], 60) == [items[0]]
    assert fit_mix(items, 59) == [items[0]]
    assert fit_mix([], 60) == []


def test_mix_and_selection_use_viewer_and_return_only_available_public_titles(config):
    app = create_app(config)
    db = app.state.database
    first = add(db, "Track 1", 25, suffix="flac")
    second = add(db, "Track 2", 35)
    long = add(db, "Long", 60.1)
    pending = add(db, "Pending", 20, status="queued")
    add(db, "No length", None)
    add(db, "Empty file", 0)
    db.save_playback("local", first, watched=True)
    db.save_playback("different", second, watched=True)
    Catalog(db).watch_later("local", [second], True)
    Catalog(db).watch_later("different", [first], True)
    with TestClient(app) as client:
        def mix(**filters):
            response = client.post("/api/library/mix", json={"minutes": 1, "filters": filters})
            assert response.status_code == 200
            assert "private-files" not in response.text
            return {item["id"] for item in response.json()}

        assert mix() == {first, second}
        assert mix(format="audio") == {first}
        assert mix(later=True) == mix(watch="unplayed") == {second}
        assert mix(watch="watched") == {first}
        assert not mix(later=True, format="audio")
        assert not mix(duration="min:60")
        assert mix(duration="max:900", q="Track 2") == {second}
        for minutes in (0, 241, True, 0.5):
            assert client.post("/api/library/mix", json={"minutes": minutes}).status_code == 422
        for key in ("viewer", "status"):
            bad = {"minutes": 30, "filters": {key: "x"}}
            assert client.post("/api/library/mix", json=bad).status_code == 422

        path = "/api/library/selection/preview"
        ids = [second, first, 999, first, pending, long]
        response = client.post(path, json={"video_ids": ids})
        assert "private-files" not in response.text
        assert [item["id"] for item in response.json()] == [second, first, long]
        assert [item["watched"] for item in response.json()] == [0, 1, 0]
        assert client.post(path, json={"video_ids": []}).status_code == 422
        assert client.post(path, json={"video_ids": [1] * 501}).status_code == 422
