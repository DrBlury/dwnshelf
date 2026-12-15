from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from dwnshelf.compatibility import BrowserCopies, CopyError
from dwnshelf.main import create_app


def add(app, path: Path) -> int:
    return app.state.database.upsert_video(
        extractor="local",
        title="A walk / in winter",
        creator_id=None,
        creator_name=None,
        source_url=None,
        media_id=path.name,
        status="available",
        file_path=str(path),
    )[0]


def wait_until_ready(client, url: str) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        status = client.get(url).json()
        if status["status"] != "preparing":
            return status
        time.sleep(0.05)
    pytest.fail("The test clip did not finish in time")


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg"
)
@pytest.mark.parametrize("audio_only", [False, True])
def test_real_playback_copy_is_seekable_and_bound_to_the_original(config, audio_only):
    app = create_app(config)
    source = config.library_dir / ("sound.flac" if audio_only else "rare.mkv")
    video_args = (
        []
        if audio_only
        else [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=15:d=2",
            "-c:v",
            "ffv1",
        ]
    )
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=f=430:d=2",
            *video_args,
            "-c:a",
            "flac",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    original = source.read_bytes()
    video_id = add(app, source)
    url = f"/api/videos/{video_id}/browser-copy"
    with TestClient(app) as client:
        info = client.get(url + "?inspect=true")
        assert "file_path" not in info.text and str(config.library_dir) not in info.text
        tracks = info.json()["tracks"]
        assert tracks["audio"] == "flac"
        assert tracks["video"] == (None if audio_only else "ffv1")
        assert client.get(url + "/stream").status_code == 404
        assert client.post(url).status_code == 202
        result = wait_until_ready(client, url)
        assert result["status"] == "ready", result
        assert client.post(url).json()["status"] == "ready"

        copy = client.get(url + "/stream", headers={"Range": "bytes=4-7"})
        assert copy.status_code == 206
        assert copy.headers["content-type"] == "video/mp4"
        assert copy.content == b"ftyp"
        assert copy.headers["cache-control"].startswith("private")
        assert client.get("/api/browser-copies").json()["files"] == 1
        download = client.get(f"/api/videos/{video_id}/stream?download=true")
        disposition = download.headers["content-disposition"]
        assert disposition.startswith("attachment") and "/" not in disposition
        assert download.content == source.read_bytes() == original

        # A same-path replacement must never return the old video.
        source.write_bytes(b"replaced")
        assert client.get(url + "/stream").status_code == 404
        assert client.get(url).json()["status"] == "idle"
        assert client.delete("/api/browser-copies").json()["files"] == 0
        assert source.read_bytes() == b"replaced"


def test_invalid_files_and_disabled_or_redirected_cache(config, tmp_path):
    app = create_app(replace(config, playback_cache_max_bytes=0))
    path = config.library_dir / "item.mkv"
    path.write_bytes(b"media")
    key = add(app, path)
    url = f"/api/videos/{key}/browser-copy"
    other = tmp_path / "outside.avi"
    other.write_bytes(b"unrelated")
    link = config.library_dir / "untrusted.avi"
    link.symlink_to(other)
    bad = add(app, link)
    with TestClient(app) as client:
        assert client.get(url).json()["status"] == "disabled"
        assert client.post(url).status_code == 409
        assert client.get(url + "/stream").status_code == 404
        assert client.post(f"/api/videos/{bad}/browser-copy").status_code == 404
        assert (
            client.get(f"/api/videos/{bad}/browser-copy?inspect=true").status_code
            == 404
        )
        assert client.get(f"/api/videos/{bad}/stream?download=true").status_code == 403
        assert not app.state.service.copies.root.exists()

    app = create_app(config)
    copies = app.state.service.copies
    victim = tmp_path / ("v1-" + "0" * 24 + ".media")
    victim.write_bytes(b"unrelated")
    copies.root.symlink_to(tmp_path, target_is_directory=True)
    with TestClient(app) as client:
        assert client.post(url).status_code == 409
        assert client.delete("/api/browser-copies").status_code == 409
        assert client.get("/api/browser-copies").json()["unavailable"]
        assert client.get("/api/browser-copies?usage=false").json() == {"active": None}
        assert client.get(url).json()["status"] == "unavailable"
    assert victim.read_bytes() == b"unrelated"


async def test_busy_repeat_cancel_and_file_replacement_cleanup(config, monkeypatch):
    app = create_app(config)
    copies: BrowserCopies = app.state.service.copies
    entries = []
    for name in ("first.mp4", "second.mp4"):
        path = config.library_dir / name
        path.write_bytes(b"video")
        entries.append(copies.source(add(app, path)))
    first, second = entries
    encoding = asyncio.Event()
    release = asyncio.Event()

    async def probe(*args):
        return {"duration": 12, "video": "h264", "audio": "aac"}

    async def delayed_encode(source, target, *args):
        target.write_bytes(b"incomplete")
        encoding.set()
        await release.wait()

    monkeypatch.setattr("dwnshelf.compatibility._probe", probe)
    monkeypatch.setattr(copies, "_encode", delayed_encode)
    await copies.prepare(first)
    await asyncio.wait_for(encoding.wait(), 3)
    assert (await copies.summary())["active"]["id"] == first.id
    assert copies.ready_path(first) is None
    assert (await copies.prepare(first))["status"] == "preparing"
    with pytest.raises(CopyError):
        await copies.prepare(second)
    with pytest.raises(CopyError):
        await copies.clear_all()
    await copies.stop(second.id)
    assert copies.active == first
    await copies.stop(first.id)
    assert not list(copies.root.iterdir())
    assert copies.active is None

    encoding.clear()
    await copies.prepare(first)
    await asyncio.wait_for(encoding.wait(), 3)
    first.path.write_bytes(b"replacement")
    release.set()
    await copies._task
    assert not list(copies.root.iterdir())
    assert copies.status(first)["status"] == "failed"
    assert copies.status(copies.source(first.id))["status"] == "idle"

    await copies.prepare(second)
    await copies.stop()
    assert copies.active is None


async def test_budget_and_failed_encoding_leave_original_and_other_files_intact(
    config, monkeypatch
):
    app = create_app(replace(config, playback_cache_max_bytes=16 * 1024**2))
    copies = app.state.service.copies
    path = config.library_dir / "old.avi"
    path.write_bytes(b"original")
    source = copies.source(add(app, path))
    copies.root.mkdir(exist_ok=True)
    other = copies.root / "private.mp4"
    other.write_bytes(b"unrelated")
    with (copies.root / ("v2-" + "1" * 24 + ".media")).open("wb") as file:
        file.truncate(15 * 1024**2)

    async def probe(*args):
        return {"video": "h264", "audio": None, "duration": 10}

    async def too_large(_, target, __, budget):
        with target.open("wb") as file:
            file.truncate(budget + 1)

    monkeypatch.setattr("dwnshelf.compatibility._probe", probe)
    monkeypatch.setattr(copies, "_encode", too_large)
    await copies.prepare(source)
    await copies._task
    assert "space" in copies.status(source)["message"]
    await copies.clear_all()
    await copies.prepare(source)
    await copies._task
    assert "storage budget" in copies.status(source)["message"]
    assert path.read_bytes() == b"original" and other.read_bytes() == b"unrelated"
    assert list(copies.root.iterdir()) == [other]


async def test_cancellation_waits_for_stale_file_cleanup(config, monkeypatch):
    app = create_app(config)
    copies = app.state.service.copies
    path = config.library_dir / "item.mkv"
    path.write_bytes(b"original")
    source = copies.source(add(app, path))
    started, release = Event(), Event()

    async def probe(*args):
        return {"duration": 12, "video": "h264", "audio": "aac"}

    def wait_for_cleanup(_):
        started.set()
        assert release.wait(5)
        return 12 * 1024**2

    def no_scan():
        pytest.fail("Activity does not need a full cache scan")

    monkeypatch.setattr("dwnshelf.compatibility._probe", probe)
    monkeypatch.setattr(copies, "_budget", wait_for_cleanup)
    monkeypatch.setattr(copies, "_usage", no_scan)
    await copies.prepare(source)
    assert await asyncio.to_thread(started.wait, 2)
    tasks = [asyncio.create_task(copies.stop()) for _ in range(2)]
    try:
        await asyncio.sleep(0.02)
        assert not any(task.done() for task in tasks)
        assert (await copies.summary(usage=False))["active"]["id"] == source.id
        assert (await copies.prepare(source))["status"] == "preparing"
    finally:
        release.set()
        await asyncio.gather(*tasks)
    assert copies.active is None
    assert path.read_bytes() == b"original"
