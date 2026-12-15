from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dwnshelf.episodes import episode
from dwnshelf.library import LibraryIndexer
from dwnshelf.main import create_app
from dwnshelf.series import series_page


def test_identification_needs_a_number_and_a_series_inside_the_library():
    root = Path("/private/videos")
    assert episode({}, title="Road.Trip.S02E10.Clip") == {
        "title": "Road Trip",
        "season": 2,
        "number": 10,
    }
    assert episode({}, path=root / "Tour" / "Season 03" / "s03e05.mp4", root=root) == {
        "title": "Tour",
        "season": 3,
        "number": 5,
    }
    assert episode(
        {"series": "Real", "season_number": "00", "episode_number": "2"},
        title="Other.S01E01",
    ) == {"title": "Real", "season": 0, "number": 2}
    assert episode({"series": "Pilot", "episode_number": 35})["season"] == 1
    for path in (
        root / "S01E01.mkv",
        root / "Season 1" / "S01E01.mkv",
        root / "Season 2026" / "001.mp4",
        Path("/private/Secret/S01E01.mkv"),
        root / "Title.s1e0.mp4",
        root / "Title.s3e7ad.m4v",
        root / "NewS01E01.mov",
    ):
        assert episode({}, path=path, root=root) is None
    for number in (True, -3, 0, None, 2.45, "3.5", "1" * 200, [], {}):
        assert episode({"series": "Ship", "episode_number": number}) is None


def test_series_api_recommendations_order_and_availability(config, database):
    def item(title: str, series: str, season: int, number: int) -> int:
        return database.upsert_video(
            title=title,
            extractor="tests",
            status="available",
            media_id=title,
            source_url=None,
            creator_id=None,
            creator_name="Harbor",
            file_path=f"/private/no-share/{title}.mkv",
            duration_seconds=100,
            raw_metadata={
                "series": series,
                "season_number": season,
                "episode_number": number,
            },
        )[0]

    b = item("Twilight", "The Shore", 1, 10)
    c = item("Noon", "The Shore", 2, 1)
    extra = item("Extras", "the shore", 0, 3)
    a = item("Dawn", "The Shore", 1, 2)
    item("Offstage", "Studio", 1, 1)
    database.set_display_title(b, "Dusk")
    database.save_playback("local", a, watched=True)
    database.save_playback("local", c, position=55, duration=100)
    with TestClient(create_app(config)) as client:
        assert client.get("/api/series?limit=1").json()["total"] == 2
        assert client.get("/api/series?offset=5").json() == {"items": [], "total": 2}
        [show] = client.get("/api/series?q=SHORE").json()["items"]
        assert show["cover_id"] == a and show["episodes"] == 4 and show["watched"] == 1
        assert show["duration_seconds"] == 400
        assert client.get("/api/search?q=Shore").json()["series"][0]["id"] == show["id"]
        url = f"/api/series?series={show['id']}"
        detail = client.get(url).json()
        assert [x["season"] for x in detail["seasons"]] == [1, 2, 0]
        assert [x["id"] for x in detail["items"]] == [a, b, c, extra]
        assert detail["next"]["id"] == c and detail["next"]["position"] == 2
        assert detail["items"][1]["title"] == "Dusk"
        assert "/private/" not in json.dumps(detail)
        assert client.get(url + "&season=1").json()["next"]["id"] == b
        assert client.get(url + "&season=0").json()["items"][0]["id"] == extra
        assert client.get(url + "&season=4").json()["next"] is None
        assert client.get(url + "&limit=1&offset=2").json()["items"][0]["id"] == c
        assert [x["id"] for x in client.get(url + f"&start={b}").json()["items"]] == [
            b,
            c,
            extra,
        ]
        assert client.get(url + "&start=12345").json()["items"] == []
        for term in ("dusk", "Twilight", "s01e10"):
            match = client.get(url, params={"q": term, "series": show["id"]}).json()
            assert [x["id"] for x in match["items"]] == [b]
        other = series_page(database, "other", show["id"], None, "", limit=1, offset=0)
        assert other["series"]["watched"] == 0 and other["next"]["id"] == a
        assert client.get("/api/home").json()["episodes"] == []
        database.save_playback("local", c, watched=True)
        assert client.get(url).json()["next"]["id"] == b
        [up_next] = client.get("/api/home").json()["episodes"]
        assert up_next["id"] == b and up_next["series_id"] == show["id"]
        assert up_next["title"] == "Dusk" and "/private/" not in json.dumps(up_next)
        assert client.put("/api/home/layout", json={"shelves": ["recent"]}).is_success
        assert client.get("/api/home").json()["episodes"] == []
        assert client.put("/api/home/layout", json={}).is_success
        database.mark_video_ignored(b)
        assert client.get("/api/home").json()["episodes"] == []
        assert client.get(url).json()["next"]["id"] == extra
        database.save_playback("local", extra, watched=True)
        assert client.get(url).json()["next"]["id"] == a
        assert client.get("/api/series?series=x").status_code == 422
        assert client.get(url + "&season=-1").status_code == 422
        assert client.get("/api/series?series=" + "a" * 24).json()["series"] is None


def test_edit_hide_and_restore_saves_the_latest_detected_match(
    config, database, monkeypatch
):
    folder = config.library_dir / "Workshop"
    folder.mkdir()
    path = folder / "Show S03E02.mp4"
    path.write_bytes(b"sample")
    sidecar = path.with_suffix(".info.json")
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: {})
    scanner = LibraryIndexer(database, config.library_dir)
    scanner.scan()
    with TestClient(create_app(config)) as client:
        [video] = client.get("/api/videos").json()
        url = f"/api/videos/{video['id']}"

        def details():
            return client.get(url + "/details").json()

        assert details()["episode"]["number"] == 2
        custom = {"mode": "set", "title": "The   Workshop", "season": 0, "number": 1}
        for invalid in [
            {"mode": "set"},
            dict(custom, season=-1),
            dict(custom, title="   "),
            dict(custom, number=True),
            dict(custom, number=0),
            dict(custom, season=10000),
        ]:
            assert client.put(url + "/episode", json=invalid).status_code == 422
        assert client.put(url + "/episode", json=custom).status_code == 200
        sidecar.write_text(json.dumps({"series": "Updates", "episode_number": 5}))
        scanner.scan()
        saved = details()
        assert saved["episode"]["title"] == "The Workshop" and saved["episode_edited"]
        assert saved["episode_detected"] == {
            "title": "Updates",
            "season": 1,
            "number": 5,
        }
        assert (
            client.put(url + "/episode", json={"mode": "standalone"}).status_code == 200
        )
        scanner.scan()
        assert (
            details()["episode"] is None
            and client.get("/api/series").json()["total"] == 0
        )
        assert client.put(url + "/episode", json={"mode": "auto"}).status_code == 200
        assert (
            details()["episode"]["title"] == "Updates"
            and not details()["episode_edited"]
        )
        sidecar.unlink()
        scanner.scan()
        assert details()["episode"]["title"] == "Show"
        assert client.put("/api/videos/98765/episode", json=custom).status_code == 404
        assert path.read_bytes() == b"sample"


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg"
)
def test_real_mp4_episode_tags_and_download_repair(config, database):
    path = config.library_dir / "Clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:size=64x64:duration=1",
            "-c:v",
            "libx264",
            "-metadata",
            "show=Pictures",
            "-metadata",
            "episode_sort=11",
            "-metadata",
            "season_number=2",
            str(path),
        ],
        timeout=15,
        check=True,
    )
    LibraryIndexer(database, config.library_dir).scan()
    with TestClient(create_app(config)) as client:
        [video] = client.get("/api/videos").json()
        url = f"/api/videos/{video['id']}/details"
        match = client.get(url).json()["episode"]
        assert (
            match["title"] == "Pictures"
            and match["number"] == 11
            and match["season"] == 2
        )
        database.update_video_file_details(
            video["id"],
            catalog_fields={
                "series": "A Studio",
                "season_number": 2,
                "episode_number": 12,
            },
        )
        assert client.get(url).json()["episode"]["number"] == 12
