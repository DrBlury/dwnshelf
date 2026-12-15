from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
from dataclasses import replace
from threading import Event

import pytest

from dwnshelf.background import run_thread_job
from dwnshelf.service import DwnshelfService, PreviewBusyError
from dwnshelf.ytdlp import ProbeResult, YtDlpClient, YtDlpError


@pytest.mark.skipif(os.name != "posix", reason="POSIX process descriptors")
async def test_metadata_deadline_includes_child_exit_after_pipes_close(tmp_path):
    client = YtDlpClient(sys.executable, tmp_path)
    script = "import os,time;os.close(1);os.close(2);time.sleep(30)"
    with pytest.raises(YtDlpError, match="time limit"):
        await asyncio.wait_for(client._run(["-c", script], timeout=0.05), timeout=2)


async def test_oversized_metadata_does_not_deadlock_process_cleanup(tmp_path, monkeypatch):
    client = YtDlpClient(sys.executable, tmp_path)
    original = client._read_limited

    async def small_reader(stream, *, limit, label):
        return await original(stream, limit=1024, label=label)

    monkeypatch.setattr(client, "_read_limited", small_reader)
    with pytest.raises(YtDlpError, match="exceeded"):
        await asyncio.wait_for(
            client._run(["-c", "import os,time;os.write(1,b'x'*500000);time.sleep(30)"], 10),
            timeout=3,
        )


@pytest.mark.skipif(os.name != "posix", reason="Executable script fixture")
async def test_missing_media_can_be_redownloaded_with_existing_archive(tmp_path, monkeypatch):
    binary = tmp_path / "fake-ytdlp"
    binary.write_text(
        f"#!{sys.executable}\n"
        "import pathlib,sys\n"
        "args=sys.argv[1:]\n"
        "if '--download-archive' in args:\n"
        "    sys.exit(0)\n"
        "template=pathlib.Path(args[args.index('--output')+1])\n"
        "target=template.parent/'video.mp4'\n"
        "target.write_bytes(b'media')\n"
        "print('__DWNSHELF_FILE__'+str(target))\n"
    )
    binary.chmod(0o700)
    (tmp_path / "download-archive.txt").write_text("samplevideo clip\n")
    client = YtDlpClient(str(binary), tmp_path)

    async def validated(url):
        return url

    async def progress(*_args):
        pass

    monkeypatch.setattr(client, "_validated_network_url", validated)
    for _ in range(2):
        path = await client.download(
            url="https://example.com/clip", destination=tmp_path / "media",
            download_format="best", write_subtitles=False, progress=progress,
        )
        assert path.read_bytes() == b"media"
        path.unlink()


async def test_partial_source_snapshot_preserves_older_memberships(config, database):
    service = DwnshelfService(config, database)
    source_url = "https://video.example/@example"
    metadata = {"channel": "Example", "channel_id": "UC-example"}
    entries = [
        {"id": value, "title": value, "url": f"https://short.example/{value}"}
        for value in ("new", "old")
    ]
    job_id = database.create_job("discover_url", payload={"url": source_url})
    await service._ingest_probe(job_id, ProbeResult(source_url, "channel", metadata, entries), False, None)
    source_id = database.list_sources()[0]["id"]
    await service._ingest_probe(
        job_id, ProbeResult(source_url, "channel", metadata, entries[:1], complete=False),
        False, source_id,
    )
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM source_videos").fetchone()[0] == 2
    await service._ingest_probe(
        job_id, ProbeResult(source_url, "channel", metadata, []), False, source_id,
    )
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM source_videos").fetchone()[0] == 0


async def test_capped_ytdlp_probe_is_not_an_authoritative_snapshot(tmp_path, monkeypatch):
    client = YtDlpClient("unused", tmp_path, max_probe_entries=1)

    async def validated(url):
        return url

    async def run(*_args, **_kwargs):
        return json.dumps({"_type": "playlist", "entries": [{"id": "new"}]}), ""

    monkeypatch.setattr(client, "_validated_network_url", validated)
    monkeypatch.setattr(client, "_run", run)
    assert not (await client.probe("https://example.com/playlist")).complete


def make_video(database):
    creator = database.upsert_creator(name="Example")
    video, _ = database.upsert_video(
        extractor="samplevideo", media_id="clip", source_url="https://short.example/clip",
        title="Clip", creator_id=creator, creator_name="Example",
    )
    return creator, video


async def test_download_rejects_creator_directory_escape(config, database, monkeypatch):
    creator, video_id = make_video(database)
    with database.connect() as connection:
        connection.execute("UPDATE creators SET directory_name=? WHERE id=?", ("../outside", creator))
    service = DwnshelfService(config, database)
    called = False

    async def download(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("must reject before writing")

    monkeypatch.setattr(service.ytdlp, "download", download)
    job_id = database.create_job("download_video", video_id=video_id)
    await service._execute_job(database.claim_next_job())
    assert not called
    assert database.get_video(video_id)["status"] == "failed"
    assert "outside the configured library" in next(job for job in database.list_jobs() if job["id"] == job_id)["error"]


async def test_thumbnail_failure_preserves_successful_download(config, database, monkeypatch):
    _, video_id = make_video(database)
    service = DwnshelfService(config, database)

    async def download(**kwargs):
        destination = kwargs["destination"]
        destination.mkdir(parents=True)
        path = destination / "clip.mp4"
        path.write_bytes(b"media")
        return path

    def broken_thumbnail(*_args, **_kwargs):
        raise RuntimeError("ffmpeg unavailable")

    monkeypatch.setattr(service.ytdlp, "download", download)
    monkeypatch.setattr(service, "_repair_video_file", broken_thumbnail)
    job_id = database.create_job("download_video", video_id=video_id)
    await service._execute_job(database.claim_next_job())
    assert database.get_video(video_id)["status"] == "available"
    assert next(job for job in database.list_jobs() if job["id"] == job_id)["status"] == "completed"
    assert any(job["kind"] == "repair_video" and job["status"] == "queued" for job in database.list_jobs())


async def test_shutdown_joins_destructive_thread_and_requires_new_review(config, database, monkeypatch):
    service = DwnshelfService(config, database)
    started, release, finished = Event(), Event(), Event()

    def mutate():
        started.set()
        assert release.wait(2)
        finished.set()

    async def delete(*_args):
        await run_thread_job(mutate)

    monkeypatch.setattr(service, "_delete_videos", delete)
    job_id = database.create_job("delete_videos")
    task = asyncio.create_task(service._execute_job(database.claim_next_job()))
    assert await asyncio.to_thread(started.wait, 1)
    task.cancel()
    await asyncio.sleep(0)
    # A second shutdown request must still wait for the filesystem operation.
    task.cancel()
    await asyncio.sleep(0.01)
    assert not task.done()
    assert next(job for job in database.list_jobs() if job["id"] == job_id)["status"] == "running"
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()
    assert next(job for job in database.list_jobs() if job["id"] == job_id)["status"] == "cancelled"


def test_duplicate_preview_lock_wait_is_bounded(config, database):
    service = DwnshelfService(replace(config, preview_generation_wait_seconds=0.01), database)
    lock = service._preview_generation_locks[1]
    lock.acquire()
    started = time.monotonic()
    try:
        with pytest.raises(PreviewBusyError):
            service.resolve_preview_frame({"id": 1, "file_size_bytes": 100}, 0)
    finally:
        lock.release()
    assert time.monotonic() - started < 0.5


async def test_transient_queue_error_does_not_stop_worker(config, database, monkeypatch):
    service = DwnshelfService(replace(config, job_poll_seconds=0.01), database)
    service._last_schedule_check = time.monotonic()
    calls = 0

    def claim():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise sqlite3.OperationalError("database is locked")
        service._stop.set()

    monkeypatch.setattr(database, "claim_next_job", claim)
    await asyncio.wait_for(service._worker_loop(), timeout=1)
    assert calls == 2


async def test_service_lifespan_can_restart_without_duplicating_background_tasks(config, database):
    service = DwnshelfService(config, database)
    await service.start()
    first = service._disk_usage_refresher
    await service.start()
    assert service._disk_usage_refresher is first
    await service.stop()
    await service.start()
    try:
        assert not service._stop.is_set()
        assert service._disk_usage_refresher is not first
    finally:
        await service.stop()


def test_service_lifespan_can_restart_on_a_different_event_loop(config, database):
    service = DwnshelfService(config, database)

    async def lifecycle():
        await service.start()
        stop_waiter = asyncio.create_task(service._stop.wait())
        # Force lazy loop bindings through contention; an uncontended acquire
        # would hide reuse of locks/semaphores from the previous event loop.
        await service._thumbnail_hydration_slots.acquire()
        slot_waiter = asyncio.create_task(service._thumbnail_hydration_slots.acquire())
        await service._cache_maintenance_lock.acquire()
        cache_waiter = asyncio.create_task(service._cache_maintenance_lock.acquire())
        await asyncio.sleep(0)
        service._thumbnail_hydration_slots.release()
        service._cache_maintenance_lock.release()
        await slot_waiter
        await cache_waiter
        service._thumbnail_hydration_slots.release()
        service._cache_maintenance_lock.release()
        await service.stop()
        assert await stop_waiter

    asyncio.run(lifecycle())
    asyncio.run(lifecycle())
