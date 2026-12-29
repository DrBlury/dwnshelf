import errno
import io
import os
import shutil
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_auth import FakeOidcClient, oidc_config

from dwnshelf import music_import
from dwnshelf.main import create_app

IMPORT = "/api/music/import"
RAW = {"Content-Type": "application/octet-stream"}


def send(client, data, name="Song.wav", **params):
    return client.post(IMPORT, params={"filename": name, **params}, content=data, headers=RAW)


def silence():
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(32000))
    return out.getvalue()


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg")
def test_real_audio_import_is_immediate_retains_tags_and_skips_duplicate_bytes(config, tmp_path):
    source = tmp_path / "Track.flac"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
        "-t", "1", "-metadata", "artist=Field Notes", "-metadata", "album=Under Snow",
        "-metadata", "title=Morning Light", "-metadata", "track=3", "-metadata", "genre=Winter",
        str(source),
    ], check=True)
    data = source.read_bytes()
    app = create_app(config)
    indexer = app.state.service.indexer
    with TestClient(app) as client:
        upload = send(client, data[:41], "Track.FLAC").json()
        assert upload["offset"] == 41 and indexer.scan()["files_seen"] == 0
        second = send(client, data[41:100], "Track.FLAC", **upload).json()
        assert second == {"upload": upload["upload"], "offset": 100}
        completed = send(client, data[100:], "Track.FLAC", last=True, **second)
        assert completed.status_code == 200 and not completed.json()["duplicate"]
        key = completed.json()["id"]
        assert client.get(f"/api/videos/{key}/stream").content == data
        assert send(client, data, "Another.flac", last=True).json() == {"id": key, "duplicate": True}
        assert indexer.scan()["files_seen"] == 1
        assert client.get("/api/music/summary").json()["tracks"] == 1
        (song,) = client.get("/api/music/tracks").json()["items"]
        assert song["title"] == "Morning Light" and song["artist"] == "Field Notes"
        assert song["album_title"] == "Under Snow" and song["track"] == 3
        assert song["duration_seconds"] == pytest.approx(1, abs=0.1)
        assert [tag["name"] for tag in client.get("/api/tags").json()] == ["Winter"]
        assert app.state.database.list_jobs() == []
        movie = tmp_path / "movie.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=16x16:duration=1",
            "-c:v", "mpeg4", str(movie),
        ], check=True)
        assert send(client, movie.read_bytes(), "Fake.m4a", last=True).status_code == 422
        assert send(client, b"not a song", last=True).status_code == 422
        assert indexer.scan()["files_seen"] == 1
        assert not list(config.library_dir.rglob("*.part"))


def test_import_retries_offsets_expiration_and_cancellation(config):
    app = create_app(config)
    with TestClient(app) as client:
        progress = send(client, b"one").json()
        token = progress["upload"]
        assert send(client, b"two", offset=4, upload=token).status_code == 409
        assert send(client, b"two", "Other.wav", **progress).status_code == 409
        assert send(client, b"two", **progress).json() == {"upload": token, "offset": 6}
        assert client.delete(f"{IMPORT}/{token}").json() == {"cancelled": True}
        assert send(client, b"late", offset=6, upload=token).status_code == 404
        assert not list(config.library_dir.rglob("*.part"))
        expired = send(client, b"expires").json()
        (part,) = config.library_dir.rglob("*.part")
        past = time.time() - 2 * music_import.MAX_AGE
        os.utime(part, (past, past))
        unrelated = part.parent / "unrelated.part"
        unrelated.write_bytes(b"untouched")
        os.utime(unrelated, (past, past))
        current = send(client, b"a" * music_import.CHUNK_BYTES).json()
        assert current["offset"] == music_import.CHUNK_BYTES
        assert not part.exists() and unrelated.read_bytes() == b"untouched"
        assert send(client, b"late", **expired).status_code == 404


def test_import_boundaries_leave_no_pending_files(config):
    app = create_app(replace(config, max_request_body_bytes=music_import.CHUNK_BYTES))
    with TestClient(app) as client:
        for name in ("", ".hidden.mp3", "no-ext", "../song.wav", "folder\\song.mp3",
                     "title\x00.mp3", "bad.mp4", "x" * 250 + ".wav"):
            assert send(client, b"x", name).status_code == 422
        assert send(client, b"x", upload="../filename").status_code == 422
        assert send(client, b"x", offset=1).status_code == 409
        assert send(client, b"").status_code == 422
        assert send(client, b"x", offset=music_import.MAX_BYTES).status_code == 413
        assert send(client, b"x" * (music_import.CHUNK_BYTES + 1)).status_code == 413
        assert client.post(IMPORT, params={"filename": "song.wav"}, json={}).status_code == 415
        assert not list(config.library_dir.iterdir())


def test_upload_belongs_to_the_original_viewer(config):
    app = create_app(oidc_config(config))
    with TestClient(app, follow_redirects=False) as client:
        def login(subject):
            app.state.oidc_client = FakeOidcClient(
                {"sub": subject, "email": "owner@example.com", "email_verified": True},
            )
            client.get("/auth/login")
            client.get("/auth/callback")

        assert send(client, b"test").status_code == 401
        login("first")
        progress = send(client, b"start").json()
        cancel = f"{IMPORT}/{progress['upload']}"
        login("second")
        assert send(client, b"next", **progress).status_code == 404
        assert client.delete(cancel).status_code == 404
        login("first")
        assert send(client, b"next", **progress).json()["offset"] == 9
        assert client.delete(cancel).status_code == 200


def test_imports_do_not_overwrite_existing_files_or_follow_directory_links(config, tmp_path, monkeypatch):
    app = create_app(config)
    folder = config.library_dir / "Music Imports"
    outside = tmp_path / "outside"
    outside.mkdir()
    folder.symlink_to(outside, target_is_directory=True)
    data = silence()
    monkeypatch.setattr(music_import, "probe_local", lambda *_: {"kind": "audio", "duration": 1})
    with TestClient(app) as client:
        assert send(client, data, last=True).status_code == 409
        assert not list(outside.iterdir())
        folder.unlink()
        folder.mkdir()
        original = folder / "Song.wav"
        original.write_bytes(b"original")
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: send(client, data, last=True).json(), range(2)))
        assert sorted(item["duplicate"] for item in results) == [False, True]
        assert results[0]["id"] == results[1]["id"]
        assert original.read_bytes() == b"original"
        assert (folder / "Song (2).wav").read_bytes() == data
        stored = Path(app.state.database.get_video(results[0]["id"])["file_path"])
        assert stored == folder / "Song (2).wav"
        assert not list(config.library_dir.rglob("*.part"))


def test_import_without_hard_links_publishes_only_complete_files(config, monkeypatch):
    app = create_app(config)
    indexer = app.state.service.indexer
    folder = config.library_dir / "Music Imports"
    folder.mkdir()
    original = folder / "Song.wav"
    original.write_bytes(b"untouched")
    data = silence()

    def unsupported(*_):
        raise OSError(errno.ENOTSUP, "No hard links on this volume")

    monkeypatch.setattr(music_import.os, "link", unsupported)
    monkeypatch.setattr(music_import, "probe_local", lambda *_: {"kind": "audio", "duration": 1})
    with TestClient(app) as client:
        progress = send(client, data[:32]).json()
        assert list(folder.rglob("*.wav")) == [original]
        result = send(client, data[32:], last=True, **progress).json()
        path = Path(app.state.database.get_video(result["id"])["file_path"])
        assert path.parent.parent == folder and path.name == original.name
        assert path.read_bytes() == data and original.read_bytes() == b"untouched"
        assert send(client, data, last=True).json() == {"id": result["id"], "duplicate": True}

        def fail_indexing(*_):
            raise OSError("Temporary storage problem")

        monkeypatch.setattr(indexer, "index_file", fail_indexing)
        assert send(client, data + b"x", last=True).status_code == 507
        assert set(folder.rglob("*.wav")) == {path, original}
        assert not list(folder.rglob("*.part"))
        assert list(folder.glob("Import-*")) == [path.parent]


def test_upload_missing_expired_and_interrupted_writes(config, monkeypatch):
    app = create_app(config)
    with TestClient(app) as client:
        assert client.delete(f"{IMPORT}/{'a' * 48}").status_code == 404
        assert not list(config.library_dir.iterdir())
        partial = send(client, b"start").json()
        (part,) = config.library_dir.rglob("*.part")
        past = time.time() - 2 * music_import.MAX_AGE
        os.utime(part, (past, past))
        assert send(client, b"end", last=True, **partial).status_code == 404
        assert not part.exists()

        real_fdopen = os.fdopen

        def failing_fdopen(*args):
            stream = real_fdopen(*args)

            def partial_write(data):
                os.write(stream.fileno(), data[:1])
                raise OSError(errno.ENOSPC, "Disk full")

            stream.write = partial_write
            return stream

        active = send(client, b"start").json()
        with monkeypatch.context() as patch:
            patch.setattr(music_import.os, "fdopen", failing_fdopen)
            assert send(client, b"broken", **active).status_code == 507
            assert send(client, b"broken").status_code == 507
        assert not list(config.library_dir.rglob("*.part"))
        assert send(client, b"retry").json()["offset"] == 5
