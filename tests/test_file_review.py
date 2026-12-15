import asyncio
import os
import time
from pathlib import Path
from threading import Event

from fastapi.testclient import TestClient

from dwnshelf.main import create_app


def add(app, name: str, data: bytes | None, path: Path | None = None) -> int:
    path = path or app.state.config.library_dir / f"{name}.mp4"
    if data is not None:
        path.write_bytes(data)
    return app.state.database.upsert_video(
        extractor="local",
        title=name,
        media_id=name,
        creator_id=None,
        creator_name=None,
        source_url=None,
        status="available",
        file_path=str(path),
        file_size_bytes=len(data) if data else None,
    )[0]


def test_file_check_excludes_hard_links_and_unrelated_paths(
    config, tmp_path, monkeypatch
):
    app = create_app(config)
    root = config.library_dir
    a = add(app, "A", b"match")
    b = add(app, "B", b"match")
    add(app, "Different", b"other")
    add(app, "Unique", b"unique length")
    absent = add(app, "Gone", None)
    empty = add(app, "Empty", b"")
    outside = tmp_path / "secret.mp4"
    outside.write_bytes(b"match")
    (root / "link.mp4").symlink_to(outside)
    blocked = add(app, "Outside", None, root / "link.mp4")
    os.link(root / "A.mp4", root / "same.mp4")
    add(app, "Hard link", None, root / "same.mp4")
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    review = app.state.service.file_review
    digest = review._digest
    visited = []

    def track(item, *args):
        visited.append(item.path.name)
        return digest(item, *args)

    monkeypatch.setattr(review, "_digest", track)
    url = "/api/library/file-check"
    with TestClient(app) as client:
        assert client.get(url).json()["last"] is None
        assert client.post(url).json()["started"]
        deadline = time.monotonic() + 10
        while True:
            result = client.get(url)
            assert result.is_success
            assert str(tmp_path) not in result.text
            report = result.json()
            if report["phase"] == "idle":
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert sorted(visited) == ["A.mp4", "B.mp4", "Different.mp4"]
        assert report["last"]["compared"] == 3
        assert report["last"]["checked"] == 8
        assert report["duplicates"] == 2 and report["groups"] == 1
        assert report["extra_bytes"] == 5
        assert report["issues"] == 3
        assert {item["id"]: item["issue"] for item in report["items"]} == {
            absent: "unavailable",
            blocked: "unavailable",
            empty: "empty",
        }
        matches = client.get(url + "?matches=true").json()["items"]
        assert [row["id"] for row in matches] == [a, b]
        assert all(row["match_id"] == 1 for row in matches)
        assert (
            client.get(url + "?matches=true&offset=1&limit=1").json()["items"]
            == matches[1:]
        )
        assert client.get(url + "?limit=0").json()["items"] == []
        assert client.get(url + "?limit=1000").status_code == 422
        assert app.state.database.count_videos(status="available") == 8
    assert {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()} == before
    assert outside.read_bytes() == b"match"
    with TestClient(create_app(config)) as client:
        assert client.get(url + "?matches=true").json()["items"] == matches
        app.state.database.mark_video_ignored(a)
        assert client.get(url + "?matches=true").json()["duplicates"] == 0
        assert client.get(url + "?matches=true").json()["items"] == []


async def test_busy_cancel_and_changed_candidate_never_publish_false_matches(
    config, monkeypatch
):
    app = create_app(config)
    a = add(app, "One", b"one")
    b = add(app, "Two", b"one")
    review = app.state.service.file_review
    assert review.begin()
    await review._task
    assert review.report(True, 0, 10)["groups"] == 1

    digest = review._digest
    started, release = Event(), Event()

    def hold(*args):
        started.set()
        assert release.wait(5)
        return digest(*args)

    monkeypatch.setattr(review, "_digest", hold)
    add(app, "Three", b"one")
    assert review.begin()
    assert await asyncio.to_thread(started.wait, 2)
    assert not review.begin()
    review.cancel()
    assert review.report(False, 0, 0)["phase"] == "stopping"
    release.set()
    await review.close()
    assert review.status["phase"] == "cancelled"
    assert review.report(True, 0, 10)["duplicates"] == 2

    def replace(item, *args):
        if item.id == b:
            item.path.write_bytes(b"two")
        return digest(item, *args)

    monkeypatch.setattr(review, "_digest", replace)
    assert review.begin()
    await review._task
    (item,) = review.report(False, 0, 10)["items"]
    assert item["id"] == b and item["issue"] == "changed"
    assert [row["id"] for row in review.report(True, 0, 10)["items"]] == [a, 3]
    assert (config.library_dir / "Two.mp4").read_bytes() == b"two"


def test_file_check_reports_changed_size_even_without_other_candidates(config):
    app = create_app(config)
    root = config.library_dir
    key = add(app, "Truncated", b"0123456789")
    file = root / "Truncated.mp4"
    file.write_bytes(b"012345")
    review = app.state.service.file_review
    review._check()
    report = review.report(False, 0, 10)
    assert report["last"]["compared"] == 0
    assert report["issues"] == 1
    assert [(row["id"], row["issue"], row["bytes"]) for row in report["items"]] == [
        (key, "changed", 6)
    ]
    assert file.read_bytes() == b"012345"
    with app.state.database.connect() as conn:
        conn.execute("UPDATE videos SET file_size_bytes=6 WHERE id=?", (key,))
    assert review.report(False, 0, 10)["issues"] == 0
    review._check()
    assert review.report(False, 0, 10)["issues"] == 0
