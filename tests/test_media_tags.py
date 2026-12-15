from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dwnshelf import media_tags
from dwnshelf.library import LibraryIndexer
from dwnshelf.main import create_app

requires_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg"
)


def encode(*args: object) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", *map(str, args)],
        check=True,
        timeout=30,
    )


@requires_ffmpeg
def test_existing_flac_artwork_and_tags_without_sidecars(config, database, monkeypatch):
    folder = config.library_dir / "Files"
    folder.mkdir()
    media = folder / "01.flac"
    cover = Path(__file__).parents[1] / "docs/demo-assets/ocean.webp"
    encode(
        "-f",
        "lavfi",
        "-i",
        "sine=d=3",
        "-i",
        cover,
        "-map",
        "0:a",
        "-map",
        "1:v",
        "-c:a",
        "flac",
        "-c:v",
        "mjpeg",
        "-disposition:v",
        "attached_pic",
        "-metadata",
        "title=Rain over the Bay",
        "-metadata",
        "artist=Lumi",
        "-metadata",
        "album=A Crossing",
        "-metadata",
        "album_artist=Creek",
        "-metadata",
        "track=08/10",
        "-metadata",
        "disc=2/2",
        "-metadata",
        "date=2024",
        "-metadata",
        "genre=Ambient;Jazz",
        "-metadata",
        "comment=private field",
        media,
    )
    digest = hashlib.sha256(media.read_bytes()).digest()
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    [video] = database.list_videos()
    assert video["title"] == "Rain over the Bay" and video["creator_name"] == "Lumi"
    assert video["duration_seconds"] == pytest.approx(3, abs=0.1)
    assert database.library_report("local")["missing_cover"] == 0
    assert {tag["name"] for tag in database.list_tags()} == {"Ambient", "Jazz"}
    with TestClient(create_app(config)) as client:
        albums = client.get("/api/albums?q=Creek").json()
        [album] = albums["items"]
        assert album["year"] == 2024 and album["title"] == "A Crossing"
        tracks = client.get("/api/albums", params={"album": album["id"]}).json()
        [track] = tracks["items"]
        assert (track["disc"], track["track"]) == (2, 8)
        assert track["audio_format"] and "file_path" not in track
        endpoint = f"/api/videos/{video['id']}"
        detail = client.get(endpoint + "/details")
        assert detail.json()["album"]["id"] == album["id"]
        assert "private field" not in detail.text and str(folder) not in detail.text
        assert "art_index" not in detail.text
        thumb = client.get(endpoint + "/thumbnail")
        assert thumb.headers["content-type"] == "image/jpeg"
        assert thumb.content.startswith(b"\xff\xd8")
        assert (
            client.get("/api/search?q=crossing").json()["albums"][0]["id"]
            == album["id"]
        )
        # Cached images can be trimmed and created from the original again.
        for path in config.thumbnail_cache_dir.rglob("*.jpg"):
            path.unlink()
        assert client.get(endpoint + "/thumbnail").content == thumb.content
    monkeypatch.setattr(
        "dwnshelf.library.probe_local", lambda *_: pytest.fail("unnecessary probe")
    )
    indexer.scan()
    [again] = database.list_videos()
    assert again["thumbnail_path"] is None
    assert again["thumbnail_version"] == video["thumbnail_version"]
    assert hashlib.sha256(media.read_bytes()).digest() == digest
    assert list(folder.iterdir()) == [media]


@requires_ffmpeg
def test_embedded_chapters_and_sidecar_overrides(config, database, tmp_path):
    media = config.library_dir / "recording.mkv"
    meta = tmp_path / "chapter-metadata"
    meta.write_text(
        ";FFMETADATA1\ntitle=Field Notes\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\n"
        "END=1250\ntitle=Arrival\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=1250\n"
        "END=3000\ntitle=The wave\n",
        encoding="utf-8",
    )
    encode(
        "-f",
        "lavfi",
        "-i",
        "sine=d=3",
        "-i",
        meta,
        "-map_metadata",
        "1",
        "-map_chapters",
        "1",
        "-c:a",
        "flac",
        media,
    )
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    [video] = database.list_videos()
    assert video["title"] == "Field Notes"
    with TestClient(create_app(config)) as client:
        url = f"/api/videos/{video['id']}/details"
        assert client.get(url).json()["chapters"] == [
            {"start_time": 0.0, "title": "Arrival"},
            {"start_time": 1.25, "title": "The wave"},
        ]
        media.with_suffix(".info.json").write_text(
            json.dumps(
                {
                    "title": "Sidecar",
                    "chapters": [{"title": "My chapter", "start_time": 2}],
                }
            )
        )
        indexer.scan()
        result = client.get(url).json()
        assert result["video"]["title"] == "Sidecar"
        assert result["chapters"] == [{"start_time": 2.0, "title": "My chapter"}]


def test_album_edition_order_search_and_rescan(config, database, monkeypatch):
    probes = []

    def inspect(path, _):
        probes.append(path.name)
        return {
            "title": "An alternative",
            "duration": 120,
            "album": "From tags",
            "artist": "Instrumental",
        }

    monkeypatch.setattr("dwnshelf.library.probe_local", inspect)
    names = [
        (2, 1, "C"),
        (1, 10, "B"),
        (1, 2, "A"),
        (1, None, "Bonus"),
        (1, 1, "Other"),
    ]
    for disc, track, title in names:
        media = config.library_dir / (title + ".mp3")
        media.write_bytes(b"demo")
        media.with_suffix(".info.json").write_text(
            json.dumps(
                {
                    "title": title,
                    "artist": title + " artist",
                    "album": "A Compendium",
                    "album_artist": "Guest" if title == "Other" else "Group",
                    "track_number": track,
                    "disc_number": disc,
                }
            )
        )
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    indexer.scan()
    assert len(probes) == len(names)
    with TestClient(create_app(config)) as client:
        assert client.get("/api/albums").json()["total"] == 2
        assert client.get("/api/albums?offset=900").json() == {"total": 2, "items": []}
        first_page = client.get("/api/albums?limit=1").json()
        assert first_page["total"] == 2 and len(first_page["items"]) == 1
        assert "total" not in first_page["items"][0]
        [album] = client.get("/api/albums?q=group").json()["items"]
        assert album["discs"] == 2 and album["tracks"] == 4
        url = f"/api/albums?album={album['id']}"
        tracks = client.get(url).json()["items"]
        assert [track["title"] for track in tracks] == ["A", "B", "Bonus", "C"]
        assert client.get(url + "&q=bonus").json()["total"] == 1
        assert client.get(url + "&offset=1&limit=1").json()["items"][0]["title"] == "B"
        assert client.get(url + "&q=%25").json()["total"] == 0
        assert client.get("/api/albums?album=/").status_code == 422
        (config.library_dir / "B.mp3").write_bytes(b"new")
        (config.library_dir / "B.info.json").unlink()
        indexer.scan()
        assert probes[len(names) :] == ["B.mp3"]
        assert client.get(url).json()["total"] == 3
        assert client.get("/api/albums?q=from+tags").json()["total"] == 1
        database.mark_video_ignored(tracks[0]["id"])
        assert client.get(url).json()["total"] == 2


def test_local_tag_probe_limits_and_bounds(monkeypatch, tmp_path):
    command = []

    def read(args):
        command.extend(args)
        return b'{"format":{"tags":{"title":"Hi","track":"-5","disc":"Z","comment":"private"}}}'

    assert media_tags._read([sys.executable, "-c", "print('x'*1100000)"]) == b""
    assert (
        media_tags._read([sys.executable, "-c", "import time; time.sleep(2)"], 0.05)
        == b""
    )
    monkeypatch.setattr(media_tags, "_read", read)
    assert media_tags.probe_local(tmp_path / "demo.mp3") == {"title": "Hi"}
    assert command[command.index("-protocol_whitelist") + 1] == "file"
    assert "comment" not in command[command.index("-show_entries") + 1]
    assert "concat" not in command[command.index("-format_whitelist") + 1]


@requires_ffmpeg
@pytest.mark.parametrize("filename", ["Plain.mp4", "Plain.flac"])
def test_scanned_bare_media_gets_cached_automatic_art_without_source_writes(
    config,
    database,
    filename,
    monkeypatch,
):
    path = config.library_dir / filename
    video = path.suffix == ".mp4"
    source = "testsrc2=s=320x180:d=1" if video else "sine=d=2"
    encode("-f", "lavfi", "-i", source, path)
    original = path.read_bytes()
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    [item] = database.list_videos()
    assert item["extractor"] == "local"
    url = f"/api/videos/{item['id']}/thumbnail"
    app = create_app(config)
    with TestClient(app) as client:
        response = client.get(url)
        assert response.status_code == 200 and response.content.startswith(b"\xff\xd8")
        assert response.headers["x-thumbnail-storage"] == "ssd-cache"
        entry = database.get_video(item["id"])
        assert entry["thumbnail_path"] is None
        assert app.state.service.resolve_thumbnail_path(entry) is None
        assert path.read_bytes() == original and list(config.library_dir.iterdir()) == [
            path
        ]
        monkeypatch.setattr(
            media_tags, "cover_bytes", lambda *a, **k: pytest.fail("not cached")
        )
        assert client.get(url).content == response.content
        path.with_suffix(".jpg").write_bytes(b"my cover")
        indexer.scan()
        assert client.get(url).content == b"my cover"


def test_retagged_file_updates_automatic_art_albums_chapters_and_genres(
    config, database, monkeypatch
):
    media = config.library_dir / "01.mp3"
    media.write_bytes(b"before")
    initial = {
        "album": "Archive",
        "duration": 12,
        "tags": ["Rock"],
        "kind": "audio",
        "chapters": [{"title": "Coda", "start_time": 8}],
        "artist": "June",
    }
    monkeypatch.setattr("dwnshelf.library.probe_local", lambda *_: initial)
    indexer = LibraryIndexer(database, config.library_dir)
    indexer.scan()
    [first] = database.list_videos()
    assert database.list_tags()[0]["name"] == "Rock"
    media.write_bytes(b"replacement with new metadata")
    initial = {"duration": 20, "kind": "audio", "title": "II"}
    indexer.scan()
    [new] = database.list_videos()
    assert new["id"] == first["id"]
    assert new["thumbnail_version"] > first["thumbnail_version"]
    assert database.list_tags() == []
    with TestClient(create_app(config)) as client:
        assert client.get("/api/albums").json()["total"] == 0
        info = client.get(f"/api/videos/{first['id']}/details").json()
        assert info["chapters"] == [] and info["video"]["title"] == "II"
