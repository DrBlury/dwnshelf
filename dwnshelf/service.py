from __future__ import annotations

import asyncio
import functools
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import cleanup, media_tags
from .background import run_thread_job
from .compatibility import BrowserCopies, CopyError
from .config import Config
from .db import Database, SourceDeletedError, deletion_review_token
from .file_review import FileReview
from .importer import parse_ytdl_sub_yaml
from .library import (
    LibraryIndexer,
    catalog_fields,
    find_local_thumbnail,
    probe_duration,
    probe_stream_types,
)
from .plugins import (
    PluginContext,
    PluginRegistry,
    PluginUnavailableError,
    build_plugin_registry,
)
from .profiles import SourceProfile
from .ytdlp import (
    ProbeResult,
    YtDlpClient,
    canonical_extractor,
    creator_fields,
    media_id,
    thumbnail_url,
    validate_public_url,
)

logger = logging.getLogger(__name__)


def _video_url(
    entry: dict[str, Any], source_url: str, subscriptions: SourceProfile | None
) -> str | None:
    for key in ("webpage_url", "original_url", "url"):
        value = entry.get(key)
        if isinstance(value, str):
            try:
                return validate_public_url(value)
            except ValueError:
                pass
    identifier = entry.get("id")
    if (
        subscriptions
        and subscriptions.matches_url(source_url)
        and isinstance(identifier, str)
        and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", identifier)
    ):
        return f"{subscriptions.origin}/watch?v={identifier}"
    return None


def _entry_extractor(entry: dict[str, Any], parent_extractor: str) -> str:
    if any(entry.get(key) for key in ("extractor_key", "extractor", "ie_key")):
        return canonical_extractor(entry)
    return parent_extractor


class PreviewBusyError(RuntimeError):
    """Raised when bounded preview generation is already saturated."""


class DwnshelfService:
    REMOTE_HYDRATION_RETRY_SECONDS = 60
    PREVIEW_FRAME_COUNT = 8

    def __init__(
        self,
        config: Config,
        database: Database,
        plugins: PluginRegistry | None = None,
    ):
        self.config = config
        self.database = database
        self.file_review = FileReview(database, config.library_dir)
        self.copies = BrowserCopies(config, database, self._confined_media_path)
        runtime_cookie_file = self._stage_cookie_file(config)
        self.plugins = plugins or build_plugin_registry(
            PluginContext(
                cookie_file=runtime_cookie_file,
                plugin_cookie_file=config.plugin_cookie_file,
                source_profiles=config.source_profiles,
            ),
            disabled_plugins=config.disabled_plugins,
        )
        self.ytdlp = YtDlpClient(
            config.ytdlp_binary,
            config.data_dir,
            max_probe_entries=config.max_probe_entries,
            cookie_file=runtime_cookie_file,
            source_adapters=self.plugins.source_adapters,
            download_stall_seconds=config.download_stall_seconds,
        )
        self.indexer = LibraryIndexer(database, config.library_dir, config.ffprobe_binary)
        self._worker: asyncio.Task[None] | None = None
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._stop = asyncio.Event()
        self._last_schedule_check = 0.0
        # Full metadata extraction is CPU-heavy. Keep it deliberately below the
        # worker load so thumbnail discovery can never starve the web process on
        # a small NAS, and bound the backlog against stale polling browser tabs.
        self._thumbnail_hydration_slots = asyncio.Semaphore(1)
        self._thumbnail_hydration_pending_limit = 8
        self._thumbnail_hydration_failures: dict[int, float] = {}
        self._thumbnail_hydration_tasks: dict[int, asyncio.Task[None]] = {}
        self._thumbnail_path_cache: dict[int, Path] = {}
        self._thumbnail_cache_warmer: asyncio.Task[None] | None = None
        self._thumbnail_cache_processed = 0
        self._thumbnail_cache_total = 0
        self._thumbnail_cache_errors = 0
        self._cache_maintainer: asyncio.Task[None] | None = None
        self._cache_maintenance_lock = asyncio.Lock()
        self._cache_status: dict[str, dict[str, Any]] = {
            "thumbnail": {
                "bytes": 0,
                "files": 0,
                "limit_bytes": config.thumbnail_cache_max_bytes,
                "evictions": 0,
                "ready": False,
            },
            "preview": {
                "bytes": 0,
                "files": 0,
                "limit_bytes": config.preview_cache_max_bytes,
                "evictions": 0,
                "ready": False,
            },
        }
        self._cache_last_maintained_at: str | None = None
        self._disk_usage_refresher: asyncio.Task[None] | None = None
        self._disk_usage: dict[str, int | float | None] = {
            "free": None,
            "total": None,
            "updated_at": None,
            "errors": 0,
        }
        # Hover previews are generated on demand. A small global bound prevents a
        # page full of simultaneous hovers from turning into an ffmpeg fork storm,
        # while striped per-video locks deduplicate the same requested frame.
        self._preview_generation_slots = threading.BoundedSemaphore(2)
        self._preview_generation_locks = [threading.Lock() for _ in range(64)]

    @staticmethod
    def _stage_cookie_file(config: Config) -> Path | None:
        source = config.cookie_file
        if not source or not source.is_file():
            return None
        destination = config.data_dir / "runtime-cookies.txt"
        # The cookie contents must never be visible with the process umask's
        # default permissions, including during initial creation or replacement.
        with tempfile.NamedTemporaryFile(dir=config.data_dir, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            shutil.copyfile(source, temporary)
            temporary.chmod(0o600)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination

    async def start(self) -> None:
        if self._event_loop is not None:
            return
        # A lifespan may restart on a new event loop (TestClient and embedded
        # hosts do this). clear() does not remove an asyncio primitive's loop
        # binding, so create fresh synchronization objects after full shutdown.
        self._stop = asyncio.Event()
        self._thumbnail_hydration_slots = asyncio.Semaphore(1)
        self._cache_maintenance_lock = asyncio.Lock()
        self._event_loop = asyncio.get_running_loop()
        self.database.recover_interrupted_jobs()
        await asyncio.to_thread(
            self.database.prune_finished_jobs,
            retain_days=self.config.job_history_days,
            retain_limit=self.config.job_history_limit,
        )
        self._disk_usage_refresher = asyncio.create_task(
            self._refresh_disk_usage_loop(), name="disk-usage-refresher"
        )
        self._cache_maintainer = asyncio.create_task(
            self._cache_maintenance_loop(), name="derived-cache-maintainer"
        )
        if self.config.scan_on_start:
            self.database.create_job(
                "scan_library", message="Startup library reconciliation", deduplicate=True
            )
        if self.config.worker_enabled:
            self._worker = asyncio.create_task(self._worker_loop(), name="dwnshelf-worker")
            self._thumbnail_cache_warmer = asyncio.create_task(
                self._warm_thumbnail_cache(), name="thumbnail-cache-warmer"
            )

    async def stop(self) -> None:
        self._stop.set()
        self.file_review.cancel()
        await self.copies.stop()
        await self.file_review.close()
        if self._worker:
            self._worker.cancel()
            with suppress(asyncio.CancelledError):
                await self._worker
        if self._thumbnail_cache_warmer:
            self._thumbnail_cache_warmer.cancel()
            with suppress(asyncio.CancelledError):
                await self._thumbnail_cache_warmer
        if self._disk_usage_refresher:
            self._disk_usage_refresher.cancel()
            with suppress(asyncio.CancelledError):
                await self._disk_usage_refresher
        if self._cache_maintainer:
            self._cache_maintainer.cancel()
            with suppress(asyncio.CancelledError):
                await self._cache_maintainer
        hydration_tasks = list(self._thumbnail_hydration_tasks.values())
        for task in hydration_tasks:
            task.cancel()
        if hydration_tasks:
            await asyncio.gather(*hydration_tasks, return_exceptions=True)
        self._thumbnail_hydration_tasks.clear()
        self._event_loop = None

    def thumbnail_cache_status(self) -> dict[str, Any]:
        return {
            "directory": str(self.config.thumbnail_cache_dir),
            "processed": self._thumbnail_cache_processed,
            "total": self._thumbnail_cache_total,
            "errors": self._thumbnail_cache_errors,
            "warming": bool(
                self._thumbnail_cache_warmer
                and not self._thumbnail_cache_warmer.done()
            ),
        }

    def preview_cache_status(self) -> dict[str, Any]:
        return {
            "directory": str(self.config.preview_cache_dir),
            "frame_count": self.PREVIEW_FRAME_COUNT,
        }

    def disk_usage_status(self) -> dict[str, int | float | None]:
        return dict(self._disk_usage)

    def cache_status(self) -> dict[str, Any]:
        return {
            "thumbnail": dict(self._cache_status["thumbnail"]),
            "preview": dict(self._cache_status["preview"]),
            "last_maintained_at": self._cache_last_maintained_at,
            "maintenance_running": self._cache_maintenance_lock.locked(),
        }

    async def _refresh_disk_usage_loop(self) -> None:
        while not self._stop.is_set():
            try:
                usage = await asyncio.to_thread(shutil.disk_usage, self.config.library_dir)
                self._disk_usage.update(
                    free=int(usage.free),
                    total=int(usage.total),
                    updated_at=time.monotonic(),
                )
            except OSError:
                self._disk_usage["errors"] = int(self._disk_usage["errors"] or 0) + 1
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=60)
            except TimeoutError:
                continue

    @staticmethod
    def _prune_cache_directory(root: Path, limit_bytes: int) -> dict[str, int | bool]:
        now = time.time()
        files: list[tuple[float, Path, int]] = []
        total = 0
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if path.name.startswith("."):
                if stat.st_mtime < now - 3600:
                    path.unlink(missing_ok=True)
                continue
            size = max(0, int(stat.st_size))
            total += size
            files.append((stat.st_mtime, path, size))

        evictions = 0
        for modified, path, size in sorted(files):
            if total <= limit_bytes:
                break
            # Avoid racing a response or generation that just touched this file.
            if modified >= now - 300:
                continue
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                continue
            total -= size
            evictions += 1
        return {
            "bytes": max(0, total),
            "files": max(0, len(files) - evictions),
            "evictions": evictions,
            "ready": True,
        }

    async def trim_caches(self) -> dict[str, Any]:
        async with self._cache_maintenance_lock:
            for name, root, limit in (
                (
                    "thumbnail",
                    self.config.thumbnail_cache_dir,
                    self.config.thumbnail_cache_max_bytes,
                ),
                (
                    "preview",
                    self.config.preview_cache_dir,
                    self.config.preview_cache_max_bytes,
                ),
            ):
                result = await run_thread_job(
                    self._prune_cache_directory, root, limit
                )
                previous_evictions = int(self._cache_status[name]["evictions"])
                result["limit_bytes"] = limit
                result["evictions"] = previous_evictions + int(result["evictions"])
                self._cache_status[name] = result
            self._cache_last_maintained_at = datetime.now(UTC).isoformat(
                timespec="seconds"
            )
        return self.cache_status()

    async def _cache_maintenance_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.trim_caches()
            except OSError:
                logger.warning("Derived cache maintenance failed; will retry", exc_info=True)
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self.config.cache_maintenance_seconds
                )
            except TimeoutError:
                continue

    @staticmethod
    def _touch_cache_file(path: Path) -> None:
        try:
            if path.stat().st_mtime < time.time() - 3600:
                path.touch()
        except OSError:
            pass

    async def _warm_thumbnail_cache(self) -> None:
        """Populate the SSD cache gradually without delaying application startup."""
        await asyncio.sleep(2)
        self._thumbnail_cache_total = await asyncio.to_thread(
            self.database.count_thumbnail_cache_candidates
        )
        before_id: int | None = None
        while not self._stop.is_set():
            videos = await asyncio.to_thread(
                self.database.thumbnail_cache_candidates,
                before_id=before_id,
                limit=250,
            )
            if not videos:
                return
            for video in videos:
                if self._stop.is_set():
                    return
                was_cached = self._existing_thumbnail_cache_path(video) is not None
                try:
                    await run_thread_job(self.resolve_thumbnail_path, video)
                except (OSError, ValueError):
                    self._thumbnail_cache_errors += 1
                self._thumbnail_cache_processed += 1
                if not was_cached:
                    # Throttle only array reads. Existing SSD entries are checked as
                    # quickly as possible after a restart.
                    await asyncio.sleep(0.01)
            before_id = int(videos[-1]["id"])

    async def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                if time.monotonic() - self._last_schedule_check >= 60:
                    await run_thread_job(self._schedule_due_sources)
                    self._last_schedule_check = time.monotonic()
                job = await run_thread_job(self.database.claim_next_job)
            except (sqlite3.Error, OSError):
                logger.warning("Job queue temporarily unavailable; will retry", exc_info=True)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.config.job_poll_seconds)
                except TimeoutError:
                    pass
                continue
            if job is None:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.config.job_poll_seconds)
                except TimeoutError:
                    continue
                continue
            await self._execute_job(job)

    def _schedule_due_sources(self) -> None:
        settings = self.database.get_settings()
        try:
            interval = float(settings.get("sync_interval_hours", "6"))
        except ValueError:
            interval = 6
        for source_id in self.database.due_sources(
            interval,
            enabled_plugin_ids=self.plugins.enabled_collection_ids,
        ):
            self.database.create_job(
                "sync_source",
                source_id=source_id,
                message="Scheduled source refresh",
                deduplicate=True,
            )

    async def _execute_job(self, job: dict[str, Any]) -> None:
        job_id = str(job["id"])
        try:
            payload = json.loads(job.get("payload_json") or "{}")
            kind = job["kind"]
            if kind == "discover_url":
                await self._discover(job_id, payload)
            elif kind == "sync_source":
                source = self.database.get_source(int(job["source_id"]))
                if not source:
                    raise SourceDeletedError("Source no longer exists")
                if not self.plugins.source_is_enabled(source.get("plugin_id")):
                    raise PluginUnavailableError("Source plugin is disabled")
                await self._discover(
                    job_id,
                    {
                        "url": source["url"],
                        "auto_download": bool(source["auto_download"]),
                        "category": source.get("category") or "standard",
                        "plugin_id": source.get("plugin_id"),
                    },
                    existing_source_id=int(source["id"]),
                )
            elif kind == "download_video":
                if job.get("source_id"):
                    source = self.database.get_source(int(job["source_id"]))
                    if source and not self.plugins.source_is_enabled(source.get("plugin_id")):
                        raise PluginUnavailableError("Source plugin is disabled")
                await self._download(job_id, int(job["video_id"]))
            elif kind == "scan_library":
                await self._scan_library(job_id)
            elif kind == "import_ytdl_sub":
                await self._import_ytdl_sub(job_id, payload)
            elif kind == "repair_video":
                await self._repair_video(job_id, int(job["video_id"]), payload)
            elif kind == "repair_library":
                await self._repair_library(job_id, payload)
            elif kind == "delete_videos":
                await self._delete_videos(job_id, payload)
            else:
                raise ValueError(f"Unsupported job type: {kind}")
            self.database.update_job(job_id, status="completed", progress=1)
        except SourceDeletedError:
            self.database.delete_orphan_creators()
            self.database.update_job(
                job_id,
                status="cancelled",
                message="Cancelled because the source was deleted",
            )
        except PluginUnavailableError:
            if job.get("video_id") and job.get("kind") == "download_video":
                self.database.set_video_status(int(job["video_id"]), "discovered")
            self.database.update_job(
                job_id,
                status="cancelled",
                message="Cancelled because the source plugin is disabled",
            )
        except asyncio.CancelledError:
            deleting = job.get("kind") == "delete_videos"
            self.database.update_job(
                job_id,
                status="cancelled" if deleting else "queued",
                message=(
                    "Deletion interrupted by shutdown; review remaining files again"
                    if deleting else "Interrupted by shutdown"
                ),
            )
            raise
        except Exception as exc:  # noqa: BLE001 - job boundary persists all failures
            if job.get("video_id") and job.get("kind") == "download_video":
                self.database.set_video_status(int(job["video_id"]), "failed")
            if job.get("source_id") and job.get("kind") == "sync_source":
                self.database.mark_source_checked(int(job["source_id"]), "error")
            self.database.update_job(
                job_id,
                status="failed",
                message="Failed",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _discover(
        self,
        job_id: str,
        payload: dict[str, Any],
        existing_source_id: int | None = None,
    ) -> None:
        url = str(payload["url"])
        auto_download = bool(payload.get("auto_download", True))
        category = str(payload.get("category") or "standard")
        plugin_id = str(payload.get("plugin_id") or "") or None
        self.database.update_job(job_id, progress=0.05, message="Reading source metadata")
        probe = await self.ytdlp.probe(url)
        await self._ingest_probe(
            job_id,
            probe,
            auto_download,
            existing_source_id,
            category,
            plugin_id,
        )

    async def _ingest_probe(
        self,
        job_id: str,
        probe: ProbeResult,
        auto_download: bool,
        existing_source_id: int | None,
        category: str = "standard",
        plugin_id: str | None = None,
    ) -> None:
        await run_thread_job(
            self._ingest_probe_sync,
            job_id,
            probe,
            auto_download,
            existing_source_id,
            category,
            plugin_id,
        )

    def _ingest_probe_sync(
        self,
        job_id: str,
        probe: ProbeResult,
        auto_download: bool,
        existing_source_id: int | None,
        category: str = "standard",
        plugin_id: str | None = None,
    ) -> None:
        parent_creator_name, parent_creator_external_id = creator_fields(probe.metadata)
        parent_creator_was_missing = parent_creator_name == "Unknown creator"
        existing_source = (
            self.database.get_source(existing_source_id) if existing_source_id is not None else None
        )
        source_category = str(
            (existing_source or {}).get("category") or category or "standard"
        )
        source_plugin_id = (
            str((existing_source or {}).get("plugin_id") or plugin_id or "") or None
        )
        if parent_creator_name == "Unknown creator" and existing_source:
            imported_creator_name = str(
                existing_source.get("creator_name") or existing_source.get("title") or ""
            ).strip()
            if imported_creator_name and imported_creator_name != "Unknown creator":
                parent_creator_name = imported_creator_name
        parent_extractor = canonical_extractor(probe.metadata)
        entry_extractors = [
            _entry_extractor(entry, parent_extractor) for entry in probe.entries
        ]
        if not any(
            probe.metadata.get(key) for key in ("extractor_key", "extractor", "ie_key")
        ) and entry_extractors:
            parent_extractor = Counter(entry_extractors).most_common(1)[0][0]
        entry_media_keys = [
            (extractor, media_id(entry, extractor))
            for entry, extractor in zip(probe.entries, entry_extractors, strict=True)
        ]
        matched_creator = (
            self.database.find_dominant_available_creator(entry_media_keys)
            if parent_creator_was_missing and probe.kind == "channel"
            else None
        )
        if matched_creator:
            parent_creator_id = int(matched_creator["id"])
            parent_creator_name = str(matched_creator["name"])
            parent_creator_external_id = matched_creator.get("external_id")
            parent_extractor = str(matched_creator["extractor"])
        else:
            parent_creator_id = self.database.upsert_creator(
                name=parent_creator_name,
                extractor=parent_extractor,
                external_id=parent_creator_external_id,
                thumbnail_url=thumbnail_url(
                    {"thumbnail": probe.metadata.get("channel_thumbnail")}
                ),
            )
        parent_creator = self.database.get_creator(
            parent_creator_id, include_excluded=True
        )
        if existing_source_id is None and parent_creator and parent_creator.get("excluded"):
            # Adding the channel URL again is the deliberate opt-in path after a creator
            # was removed. Entries encountered inside other playlists stay excluded.
            self.database.set_creator_excluded(parent_creator_id, False)
        source_title = str(
            probe.metadata.get("title")
            or probe.metadata.get("playlist_title")
            or parent_creator_name
        )
        source_id = self.database.upsert_source(
            url=probe.url,
            kind=probe.kind,
            title=source_title,
            creator_id=parent_creator_id,
            auto_download=auto_download,
            category=source_category,
            plugin_id=source_plugin_id,
            metadata={
                key: probe.metadata.get(key)
                for key in ("id", "title", "channel", "channel_id", "uploader", "extractor")
                if probe.metadata.get(key) is not None
            },
            existing_source_id=existing_source_id,
        )
        entries = probe.entries
        total = max(len(entries), 1)
        queued = 0
        current_video_ids: list[int] = []
        for position, entry in enumerate(entries, start=1):
            extractor = _entry_extractor(entry, parent_extractor)
            entry_creator_name, entry_creator_external_id = creator_fields(entry)
            if entry_creator_name == "Unknown creator":
                entry_creator_name = parent_creator_name
                entry_creator_external_id = parent_creator_external_id
            creator_id = self.database.upsert_creator(
                name=entry_creator_name,
                extractor=extractor,
                external_id=entry_creator_external_id,
                thumbnail_url=thumbnail_url(
                    {"thumbnail": entry.get("channel_thumbnail")}
                ),
            )
            title = str(entry.get("title") or entry.get("id") or "Untitled video")
            entry_media_id = media_id(entry, extractor)
            video_id, _ = self.database.upsert_video(
                extractor=extractor,
                media_id=entry_media_id,
                source_url=_video_url(entry, probe.url, self.config.source_profiles.subscriptions),
                title=title,
                creator_id=creator_id,
                creator_name=entry_creator_name,
                upload_date=entry.get("upload_date") or entry.get("release_date"),
                duration_seconds=entry.get("duration"),
                description=entry.get("description"),
                thumbnail_url=thumbnail_url(entry),
                raw_metadata=entry,
            )
            current_video_ids.append(video_id)
            self.database.link_source_video(source_id, video_id, position)
            video = self.database.get_video(video_id)
            if auto_download and video and video["status"] not in {"available", "ignored"}:
                self.database.create_job(
                    "download_video",
                    source_id=source_id,
                    video_id=video_id,
                    message=f"Queued from {source_title}",
                    deduplicate=True,
                )
                queued += 1
            if position == total or position % 100 == 0:
                self.database.update_job(
                    job_id,
                    progress=0.1 + (position / total) * 0.85,
                    message=f"Catalogued {position} of {len(entries)} videos",
                )
        if probe.complete:
            self.database.reconcile_source_videos(source_id, current_video_ids)
        label = f"Catalogued {len(entries)} videos"
        if queued:
            label += f"; queued {queued} downloads"
        self.database.update_job(job_id, progress=0.98, message=label)

    async def _download(self, job_id: str, video_id: int) -> None:
        video = self.database.get_video(video_id)
        if not video:
            raise ValueError("Video no longer exists")
        if video["status"] == "available" and video.get("file_path") and Path(video["file_path"]).is_file():
            self.database.update_job(job_id, progress=1, message="Already available; skipped")
            return
        if not video.get("source_url"):
            raise ValueError("The video has no downloadable source URL")
        creator_root = self.config.library_dir / (
            video.get("creator_directory") or video.get("creator_slug") or "unknown-creator"
        )
        upload_year = str(video.get("upload_date") or "")[:4]
        season = f"Season {upload_year}" if upload_year.isdigit() else "Season Unknown"
        creator_directory = creator_root / season
        try:
            creator_directory.resolve().relative_to(self.config.library_dir.resolve())
        except ValueError as exc:
            raise ValueError("The creator directory is outside the configured library") from exc
        settings = self.database.get_settings()
        try:
            raw_metadata = json.loads(video.get("raw_metadata_json") or "{}")
        except json.JSONDecodeError:
            raw_metadata = {}
        if not isinstance(raw_metadata, dict):
            raw_metadata = {}
        # Catalog metadata can outlive a host change. Recheck direct links when
        # the worker claims them, including the page sent as the referrer.
        source_url = str(video["source_url"])
        download_url = raw_metadata.get("download_url")
        referer = raw_metadata.get("referer")
        direct = self.plugins.direct_source(
            str(video.get("extractor") or ""), str(raw_metadata.get("ie_key") or "")
        )
        uses_adapter_download = direct is not None and isinstance(download_url, str)
        if uses_adapter_download:
            profile = direct.direct_profile
            if (
                not profile
                or not profile.matches_url(source_url)
                or not profile.matches_url(download_url, media=True)
                or (referer is not None and (
                    not isinstance(referer, str) or not profile.matches_url(referer)
                ))
            ):
                raise ValueError("This saved link no longer matches its source profile. Refresh the source.")
        else:
            download_url = source_url
            referer = None
        self.database.set_video_status(video_id, "downloading")
        metadata_overrides = (
            {
                "id": video.get("media_id"),
                "title": video.get("title"),
                "extractor": video.get("extractor"),
                "extractor_key": raw_metadata.get("ie_key"),
                "webpage_url": video.get("source_url"),
                "original_url": video.get("source_url"),
                "uploader": video.get("creator_name"),
                "uploader_id": raw_metadata.get("uploader_id"),
                "channel": video.get("creator_name"),
                "channel_id": raw_metadata.get("channel_id"),
                "thumbnail": video.get("thumbnail_url"),
                "description": video.get("description"),
                "upload_date": video.get("upload_date"),
            }
            if uses_adapter_download
            else None
        )

        async def report(ratio: float, message: str) -> None:
            self.database.update_job(job_id, progress=ratio, message=message)

        final_path = await self.ytdlp.download(
            url=download_url,
            destination=creator_directory,
            download_format=settings.get(
                "download_format",
                "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            ),
            write_subtitles=settings.get("write_subtitles", "false").lower() == "true",
            progress=report,
            referer=referer,
            metadata_overrides=metadata_overrides,
        )
        metadata_path = final_path.with_name(f"{final_path.stem}.info.json")
        self.database.set_video_status(
            video_id,
            "available",
            file_path=str(final_path),
            metadata_path=str(metadata_path) if metadata_path.is_file() else None,
        )
        repaired_video = self.database.get_video(video_id)
        if repaired_video:
            try:
                await run_thread_job(
                    self._repair_video_file,
                    repaired_video,
                    duration_mode="missing",
                    thumbnail_mode="missing",
                )
            except Exception:  # noqa: BLE001 - isolate optional post-download repair
                # The media is already safely downloaded. A thumbnail failure
                # must not turn it into a failed download or trigger a redownload.
                self.database.create_job(
                    "repair_video", video_id=video_id,
                    payload={"duration_mode": "missing", "thumbnail_mode": "missing"},
                    message="Retrying details for the downloaded video", deduplicate=True,
                )
                self.database.update_job(
                    job_id, message="Downloaded; queued a separate media detail repair"
                )

    async def _scan_library(self, job_id: str) -> None:
        loop = asyncio.get_running_loop()

        def report(ratio: float, message: str) -> None:
            loop.call_soon_threadsafe(
                functools.partial(
                    self.database.update_job,
                    job_id,
                    progress=ratio,
                    message=message,
                )
            )

        stats = await run_thread_job(self.indexer.scan, report)
        self.database.update_job(
            job_id,
            progress=0.99,
            message=(
                f"Indexed {stats['indexed']} files: {stats['with_metadata']} with sidecars, "
                f"{stats['legacy']} matched from filenames"
            ),
        )

    async def _import_ytdl_sub(self, job_id: str, payload: dict[str, Any]) -> None:
        candidates = parse_ytdl_sub_yaml(
            str(payload["yaml_text"]), subscriptions=self.config.source_profiles.subscriptions
        )
        total = max(len(candidates), 1)
        auto_download = bool(payload.get("auto_download", False))
        for index, candidate in enumerate(candidates, start=1):
            creator_id = self.database.upsert_creator(
                name=candidate.name,
                extractor="imported",
            )
            source_id = self.database.upsert_source(
                url=candidate.url,
                kind=candidate.kind,
                title=candidate.name,
                creator_id=creator_id,
                auto_download=auto_download,
                metadata={"imported_from": "ytdl-sub", "config_path": candidate.config_path},
            )
            self.database.create_job(
                "sync_source",
                source_id=source_id,
                message=f"Imported from ytdl-sub: {candidate.name}",
                deduplicate=True,
            )
            self.database.update_job(
                job_id,
                progress=index / total,
                message=f"Queued {index} of {len(candidates)} sources",
            )
            await asyncio.sleep(0)
        self.database.delete_orphan_creators()

    def _confined_media_path(self, video: dict[str, Any]) -> Path:
        if not video.get("file_path"):
            raise ValueError("The video has no media file")
        path = Path(str(video["file_path"])).resolve()
        try:
            path.relative_to(self.config.library_dir.resolve())
        except ValueError as exc:
            raise ValueError("The video path is outside the configured library") from exc
        if not path.is_file():
            raise ValueError("The video file is missing")
        return path

    @staticmethod
    def _thumbnail_cache_suffix(source: Path) -> str:
        suffix = source.suffix.lower()
        return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".avif"} else ".img"

    def _thumbnail_cache_directory(self, video_id: int) -> Path:
        return self.config.thumbnail_cache_dir / f"{video_id % 256:02x}"

    def _thumbnail_cache_target(
        self, video_id: int, version: int, source: Path
    ) -> Path:
        return self._thumbnail_cache_directory(video_id) / (
            f"{video_id}-{version}{self._thumbnail_cache_suffix(source)}"
        )

    def _existing_thumbnail_cache_path(self, video: dict[str, Any]) -> Path | None:
        video_id = int(video["id"])
        version = int(video.get("thumbnail_version") or 0)
        cached = self._thumbnail_path_cache.get(video_id)
        if cached is not None:
            if cached.is_file() and cached.name.startswith(f"{video_id}-{version}."):
                self._touch_cache_file(cached)
                return cached
            self._thumbnail_path_cache.pop(video_id, None)
        cache_dir = self._thumbnail_cache_directory(video_id)
        if not cache_dir.is_dir():
            return None
        for candidate in cache_dir.glob(f"{video_id}-{version}.*"):
            if candidate.is_file():
                self._thumbnail_path_cache[video_id] = candidate
                self._touch_cache_file(candidate)
                return candidate
        return None

    def _copy_thumbnail_to_cache(
        self, video: dict[str, Any], source: Path
    ) -> Path:
        existing = self._existing_thumbnail_cache_path(video)
        if existing is not None:
            return existing
        video_id = int(video["id"])
        version = int(video.get("thumbnail_version") or 0)
        target = self._thumbnail_cache_target(video_id, version, source)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target.parent,
                prefix=f".{video_id}-{version}-",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
            shutil.copyfile(source, temporary)
            temporary.chmod(0o644)
            temporary.replace(target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        for stale in target.parent.glob(f"{video_id}-*"):
            if stale != target:
                stale.unlink(missing_ok=True)
        self._thumbnail_path_cache[video_id] = target
        self._touch_cache_file(target)
        return target

    def is_thumbnail_cache_path(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.config.thumbnail_cache_dir.resolve())
            return True
        except ValueError:
            return False

    def _remove_thumbnail_cache(self, video_id: int) -> None:
        self._thumbnail_path_cache.pop(video_id, None)
        cache_dir = self._thumbnail_cache_directory(video_id)
        if cache_dir.is_dir():
            for path in cache_dir.glob(f"{video_id}-*"):
                path.unlink(missing_ok=True)

    def _preview_cache_directory(self, video_id: int) -> Path:
        return self.config.preview_cache_dir / f"{video_id % 256:02x}"

    def preview_version(self, video: dict[str, Any]) -> str:
        """Return a stable cache key that changes when the local media size changes."""
        size = int(video.get("file_size_bytes") or 0)
        if size <= 0:
            path = self._confined_media_path(video)
            size = path.stat().st_size
            self.database.update_video_file_details(int(video["id"]), file_size_bytes=size)
        return str(size)

    def _preview_cache_target(
        self, video_id: int, version: str, frame_index: int
    ) -> Path:
        return self._preview_cache_directory(video_id) / (
            f"{video_id}-{version}-{frame_index}.jpg"
        )

    @contextmanager
    def _preview_lock(self, video_id: int):
        lock = self._preview_generation_locks[video_id % len(self._preview_generation_locks)]
        if not lock.acquire(timeout=self.config.preview_generation_wait_seconds):
            raise PreviewBusyError("Preview generation is busy; try again shortly")
        try:
            yield
        finally:
            lock.release()

    def poster_frame(self, video: dict[str, Any], position_ms: int) -> bytes:
        """Create one bounded JPEG from local media using the existing preview budget."""
        with self._preview_lock(video["id"]):
            path = self._confined_media_path(video)
            seek = position_ms / 1000
            if not self._preview_generation_slots.acquire(
                timeout=self.config.preview_generation_wait_seconds
            ):
                raise PreviewBusyError("Preview generation is busy. Try again shortly.")
            try:
                result = subprocess.run(
                    [
                        self.config.ffmpeg_binary,
                        "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
                        "-ss", f"{seek:.3f}", "-threads", "2", "-i", str(path),
                        "-map", "0:v:0", "-frames:v", "1",
                        "-vf", "scale=1280:900:force_original_aspect_ratio=decrease,setsar=1",
                        "-threads", "1", "-c:v", "mjpeg", "-q:v", "3",
                        "-f", "image2pipe", "pipe:1",
                    ],
                    check=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError("The server could not capture this frame.") from exc
            finally:
                self._preview_generation_slots.release()
            data = result.stdout
            if (result.returncode or not data.startswith(b"\xff\xd8") or
                    not data.endswith(b"\xff\xd9") or len(data) > 1024 * 1024):
                raise RuntimeError("Could not capture this frame. Choose a different moment.")
            return data

    def resolve_preview_frame(
        self, video: dict[str, Any], frame_index: int
    ) -> Path:
        if not 0 <= frame_index < self.PREVIEW_FRAME_COUNT:
            raise ValueError("Preview frame is out of range")
        video_id = int(video["id"])
        version = self.preview_version(video)
        target = self._preview_cache_target(video_id, version, frame_index)
        if target.is_file() and target.stat().st_size > 0:
            self._touch_cache_file(target)
            return target

        with self._preview_lock(video_id):
            if target.is_file() and target.stat().st_size > 0:
                self._touch_cache_file(target)
                return target
            path = self._confined_media_path(video)
            duration = video.get("duration_seconds")
            if duration is None:
                duration = probe_duration(path, self.config.ffprobe_binary)
                if duration is not None:
                    self.database.update_video_file_details(
                        video_id, duration_seconds=float(duration)
                    )
            if duration is None or float(duration) <= 0:
                raise ValueError("The video length is unavailable")

            fraction = (frame_index + 1) / (self.PREVIEW_FRAME_COUNT + 1)
            duration_value = float(duration)
            seek = max(0.0, min(duration_value * fraction, max(0.0, duration_value - 0.1)))
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=target.parent,
                    prefix=f".{video_id}-{version}-{frame_index}-",
                    suffix=".jpg",
                    delete=False,
                ) as handle:
                    temporary = Path(handle.name)
                arguments = [
                    self.config.ffmpeg_binary,
                    "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-protocol_whitelist", "file,pipe",
                    "-ss", f"{seek:.3f}", "-i", str(path),
                    "-map", "0:v:0", "-frames:v", "1",
                    "-vf", "scale=480:-2:force_original_aspect_ratio=decrease,setsar=1",
                    "-threads", "1", "-q:v", "4", str(temporary),
                ]
                acquired = self._preview_generation_slots.acquire(
                    timeout=self.config.preview_generation_wait_seconds
                )
                if not acquired:
                    raise PreviewBusyError("Preview generation is busy; try again shortly")
                try:
                    result = subprocess.run(
                        arguments,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=45,
                    )
                finally:
                    self._preview_generation_slots.release()
                if result.returncode != 0 or temporary.stat().st_size == 0:
                    raise RuntimeError(
                        result.stderr.strip()[-1000:] or "ffmpeg did not create a preview frame"
                    )
                temporary.chmod(0o644)
                temporary.replace(target)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Preview frame generation timed out") from exc
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

            for stale in target.parent.glob(f"{video_id}-*.jpg"):
                if not stale.name.startswith(f"{video_id}-{version}-"):
                    stale.unlink(missing_ok=True)
            self._touch_cache_file(target)
            return target

    def _remove_preview_cache(self, video_id: int) -> None:
        cache_dir = self._preview_cache_directory(video_id)
        if cache_dir.is_dir():
            for path in cache_dir.glob(f"{video_id}-*.jpg"):
                path.unlink(missing_ok=True)

    def resolve_thumbnail_path(
        self, video: dict[str, Any], *, automatic: bool = False,
    ) -> Path | None:
        video_id = int(video["id"])
        cached = self._existing_thumbnail_cache_path(video)
        if cached is not None:
            return cached

        configured = video.get("thumbnail_path")
        generated = self._thumbnail_cache_directory(video_id) / (
            f"{video_id}-auto-{video.get('thumbnail_version') or 0}.jpg"
        )
        if automatic and not configured and generated.is_file():
            self._touch_cache_file(generated)
            return generated
        candidates = [Path(str(configured)).resolve()] if configured else []
        if video.get("file_path"):
            candidates.append(find_local_thumbnail(Path(str(video["file_path"])).resolve()))
        root = self.config.library_dir.resolve()
        for candidate in candidates:
            if candidate is None:
                continue
            try:
                candidate.relative_to(root)
            except ValueError:
                continue
            if candidate.is_file():
                configured_path = Path(str(configured)).resolve() if configured else None
                if configured_path != candidate:
                    # Older catalog rows may predate thumbnail_path. Persist the result
                    # after the first lookup so future requests need one stat instead of
                    # probing every supported sidecar suffix on the NAS.
                    self.database.update_video_file_details(
                        video_id,
                        thumbnail_path=str(candidate),
                    )
                    video = self.database.get_video(video_id) or video
                try:
                    return self._copy_thumbnail_to_cache(video, candidate)
                except OSError:
                    # Serving from the array remains a safe fallback if the cache
                    # filesystem is temporarily unavailable.
                    return candidate
        if video.get("status") == "available":
            try:
                if video.get("art_index") is not None:
                    target = self._thumbnail_cache_target(
                        video_id, video["thumbnail_version"], Path("cover.jpg")
                    )
                    return self._media_thumbnail(video, target)
                if automatic and video.get("preview_kind"):
                    return self._media_thumbnail(video, generated)
            except (OSError, ValueError, PreviewBusyError):
                return None
        return None

    def _media_thumbnail(self, video: dict[str, Any], target: Path) -> Path | None:
        """Extract a cover once per cache version, without writing into the library."""
        video_id = int(video["id"])
        with self._preview_lock(video_id):
            if target.is_file():
                self._touch_cache_file(target)
                return target
            path = self._confined_media_path(video)
            if not self._preview_generation_slots.acquire(
                timeout=self.config.preview_generation_wait_seconds
            ):
                return None
            try:
                jpeg = media_tags.cover_bytes(
                    path, video["art_index"], self.config.ffmpeg_binary,
                    kind=video.get("preview_kind") or "",
                    duration=float(video.get("duration_seconds") or 0),
                )
            finally:
                self._preview_generation_slots.release()
            if not jpeg:
                return None
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(jpeg)
                    handle.flush()
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
            return target

    @staticmethod
    def needs_remote_details(video: dict[str, Any]) -> bool:
        return bool(
            video.get("status") not in {"available", "ignored"}
            and video.get("source_url")
            and (
                thumbnail_url(video) is None
                or video.get("duration_seconds") is None
            )
        )

    async def hydrate_remote_details(self, video: dict[str, Any]) -> dict[str, Any]:
        """Fill missing thumbnail and duration fields from one metadata request."""
        existing_thumbnail = thumbnail_url(video)
        existing_duration = video.get("duration_seconds")
        if existing_thumbnail is not None and existing_duration is not None:
            return {
                "thumbnail_url": existing_thumbnail,
                "duration_seconds": existing_duration,
            }
        video_id = int(video["id"])
        last_failure = self._thumbnail_hydration_failures.get(video_id)
        if (
            last_failure
            and time.monotonic() - last_failure < self.REMOTE_HYDRATION_RETRY_SECONDS
        ):
            raise ValueError("Remote video details are temporarily unavailable")
        source_url = video.get("source_url")
        if not source_url:
            raise ValueError("The video has no source URL")
        async with self._thumbnail_hydration_slots:
            # A request queued behind another card may already have been hydrated.
            current = await asyncio.to_thread(self.database.get_video, video_id)
            existing_thumbnail = thumbnail_url(current or {})
            existing_duration = (current or {}).get("duration_seconds")
            if existing_thumbnail is not None and existing_duration is not None:
                return {
                    "thumbnail_url": existing_thumbnail,
                    "duration_seconds": existing_duration,
                }
            try:
                metadata = await self.ytdlp.video_metadata(str(source_url))
                resolved_thumbnail = existing_thumbnail or thumbnail_url(metadata)
                resolved_duration: float | None = None
                if existing_duration is not None:
                    resolved_duration = float(existing_duration)
                elif metadata.get("duration") is not None:
                    try:
                        duration_value = float(metadata["duration"])
                        if math.isfinite(duration_value) and duration_value >= 0:
                            resolved_duration = duration_value
                    except (TypeError, ValueError):
                        pass
                if resolved_thumbnail is None and resolved_duration is None:
                    raise ValueError("The source did not provide a thumbnail or duration")
                if (
                    existing_thumbnail != resolved_thumbnail
                    or existing_duration != resolved_duration
                ):
                    await asyncio.to_thread(
                        self.database.update_video_remote_details,
                        video_id,
                        thumbnail_url=(
                            resolved_thumbnail if existing_thumbnail is None else None
                        ),
                        duration_seconds=(
                            resolved_duration if existing_duration is None else None
                        ),
                    )
                if resolved_thumbnail is None or resolved_duration is None:
                    # Some extractors legitimately omit one field. Avoid hammering them on
                    # every UI refresh while still allowing a later retry.
                    self._thumbnail_hydration_failures[video_id] = time.monotonic()
                else:
                    self._thumbnail_hydration_failures.pop(video_id, None)
                return {
                    "thumbnail_url": resolved_thumbnail,
                    "duration_seconds": resolved_duration,
                }
            except Exception:
                self._thumbnail_hydration_failures[video_id] = time.monotonic()
                raise

    async def resolve_remote_thumbnail(self, video: dict[str, Any]) -> str:
        existing = thumbnail_url(video)
        if existing:
            return existing
        details = await self.hydrate_remote_details(video)
        resolved = details.get("thumbnail_url")
        if not resolved:
            raise ValueError("The source did not provide a thumbnail")
        return str(resolved)

    def hydrate_remote_details_in_background(self, video: dict[str, Any]) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            # FastAPI keeps blocking catalog reads in its worker thread. Hand the
            # lightweight scheduler call back to the application's event loop.
            if self._event_loop is not None and self._event_loop.is_running():
                self._event_loop.call_soon_threadsafe(
                    self.hydrate_remote_details_in_background, video
                )
            return
        if not self.needs_remote_details(video):
            return
        video_id = int(video["id"])
        last_failure = self._thumbnail_hydration_failures.get(video_id)
        if (
            last_failure
            and time.monotonic() - last_failure < self.REMOTE_HYDRATION_RETRY_SECONDS
        ):
            return
        task = self._thumbnail_hydration_tasks.get(video_id)
        if task is not None and not task.done():
            return
        if len(self._thumbnail_hydration_tasks) >= self._thumbnail_hydration_pending_limit:
            return

        async def hydrate() -> None:
            try:
                await self.hydrate_remote_details(video)
            except Exception:  # noqa: BLE001 - best-effort background enrichment
                # The card remains usable with its placeholder. A later list refresh
                # retries transient extractor, cookie, and network failures.
                return
            finally:
                current = self._thumbnail_hydration_tasks.get(video_id)
                if current is asyncio.current_task():
                    self._thumbnail_hydration_tasks.pop(video_id, None)

        self._thumbnail_hydration_tasks[video_id] = asyncio.create_task(
            hydrate(),
            name=f"remote-details-hydration-{video_id}",
        )

    def hydrate_remote_thumbnail_in_background(self, video: dict[str, Any]) -> None:
        video_id = int(video["id"])
        task = self._thumbnail_hydration_tasks.get(video_id)
        if task is not None and not task.done():
            return
        if len(self._thumbnail_hydration_tasks) >= self._thumbnail_hydration_pending_limit:
            return

        async def hydrate() -> None:
            try:
                await self.resolve_remote_thumbnail(video)
            except Exception:  # noqa: BLE001 - best-effort background enrichment
                return
            finally:
                current = self._thumbnail_hydration_tasks.get(video_id)
                if current is asyncio.current_task():
                    self._thumbnail_hydration_tasks.pop(video_id, None)

        self._thumbnail_hydration_tasks[video_id] = asyncio.create_task(
            hydrate(),
            name=f"thumbnail-hydration-{video_id}",
        )

    def preview_short_videos(self, max_duration_seconds: float) -> dict[str, Any]:
        videos = self.database.short_video_candidates(max_duration_seconds)
        total_bytes = 0
        samples: list[dict[str, Any]] = []
        for video in videos:
            size = int(video.get("file_size_bytes") or 0)
            if not size:
                try:
                    size = self._confined_media_path(video).stat().st_size
                except (OSError, ValueError):
                    size = 0
            total_bytes += size
            if len(samples) < 10:
                samples.append(
                    {
                        "id": video["id"],
                        "title": video["title"],
                        "creator_name": video.get("creator_name"),
                        "duration_seconds": video.get("duration_seconds"),
                        "file_size_bytes": size,
                    }
                )
        return {
            "count": len(videos),
            "total_bytes": total_bytes,
            "max_duration_seconds": max_duration_seconds,
            "review_token": self.review_deletion_token(
                videos,
                context={"max_duration_seconds": max_duration_seconds},
            ),
            "samples": samples,
        }

    def creator_deletion_preview(self, creator_id: int) -> dict[str, Any] | None:
        preview = self.database.creator_deletion_preview(creator_id)
        if preview is None:
            return None
        result = dict(preview)
        review_videos = list(result.pop("_review_videos", []))
        context = {
            "creator_id": creator_id,
            "source_ids": sorted(int(source["id"]) for source in result["sources"]),
        }
        result["review_token"] = self.review_deletion_token(
            review_videos, context=context
        )
        return result

    def _repair_video_file(
        self,
        video: dict[str, Any],
        *,
        duration_mode: str,
        thumbnail_mode: str,
    ) -> dict[str, Any]:
        path = self._confined_media_path(video)
        duration = video.get("duration_seconds")
        if duration_mode == "refresh" or (duration_mode == "missing" and duration is None):
            duration = probe_duration(path, self.config.ffprobe_binary)

        thumbnail = self.resolve_thumbnail_path(video)
        should_generate = thumbnail_mode == "regenerate" or (
            thumbnail_mode == "missing" and thumbnail is None
        )
        if should_generate:
            output = self._thumbnail_output_path(path, int(video["id"]))
            duration_value = float(duration or 0)
            seek = min(60.0, max(0.2, duration_value * 0.1 if duration_value else 1.0))
            stream_types = probe_stream_types(path, self.config.ffprobe_binary)
            with tempfile.NamedTemporaryFile(
                prefix=".dwnshelf-thumbnail-",
                suffix=".jpg",
                dir=path.parent,
                delete=False,
            ) as temporary_file:
                temporary = Path(temporary_file.name)
            try:
                if "video" in stream_types:
                    arguments = [
                        self.config.ffmpeg_binary,
                        "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-protocol_whitelist", "file,pipe",
                        "-ss", f"{seek:.3f}", "-i", str(path),
                        "-frames:v", "1",
                        "-vf", "scale=640:-2:force_original_aspect_ratio=decrease",
                        "-threads", "1", "-q:v", "2", str(temporary),
                    ]
                elif "audio" in stream_types:
                    # Some existing .mp4 files contain audio only. A waveform is a useful
                    # local thumbnail and avoids aborting a whole-library backfill.
                    arguments = [
                        self.config.ffmpeg_binary,
                        "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-protocol_whitelist", "file,pipe",
                        "-i", str(path),
                        "-lavfi",
                        "[0:a:0]showwavespic=s=640x360:colors=0x8b5cf6[v]",
                        "-map", "[v]", "-frames:v", "1",
                        "-threads", "1", "-q:v", "2", str(temporary),
                    ]
                else:
                    raise RuntimeError("Media file does not contain a readable audio or video stream")
                result = subprocess.run(
                    arguments,
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if result.returncode != 0 or temporary.stat().st_size == 0:
                    raise RuntimeError(
                        result.stderr.strip()[-1000:] or "ffmpeg did not create a thumbnail"
                    )
                temporary.chmod(0o644)
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
            thumbnail = output.resolve()

        info = {}
        if video.get("metadata_path"):
            metadata = Path(video["metadata_path"])
            if metadata.is_file() and metadata.resolve().is_relative_to(self.config.library_dir.resolve()):
                info = self.indexer._load_sidecar(metadata)
        self.database.update_video_file_details(
            int(video["id"]),
            duration_seconds=float(duration) if duration is not None else None,
            catalog_fields=catalog_fields(info, path=path, root=self.config.library_dir.resolve()),
            thumbnail_path=str(thumbnail) if should_generate and thumbnail else None,
            file_size_bytes=path.stat().st_size,
            thumbnail_changed=should_generate,
        )
        if thumbnail and should_generate:
            self._thumbnail_path_cache.pop(int(video["id"]), None)
            current = self.database.get_video(int(video["id"])) or video
            self._copy_thumbnail_to_cache(current, thumbnail)
        return {"duration_seconds": duration, "thumbnail_path": str(thumbnail) if thumbnail else None}

    @staticmethod
    def _thumbnail_output_path(path: Path, video_id: int) -> Path:
        output = path.with_name(f"{path.stem}.thumbnail.jpg")
        try:
            name_max = os.pathconf(path.parent, "PC_NAME_MAX")
        except (OSError, ValueError):
            name_max = 255
        if len(os.fsencode(output.name)) <= name_max:
            return output
        return path.with_name(f"dwnshelf-{video_id}.thumbnail.jpg")

    async def _repair_video(
        self, job_id: str, video_id: int, payload: dict[str, Any]
    ) -> None:
        video = self.database.get_video(video_id)
        if not video:
            raise ValueError("Video no longer exists")
        self.database.update_job(job_id, progress=0.1, message="Inspecting media file")
        await run_thread_job(
            self._repair_video_file,
            video,
            duration_mode=str(payload.get("duration_mode", "none")),
            thumbnail_mode=str(payload.get("thumbnail_mode", "none")),
        )
        self.database.update_job(job_id, progress=0.98, message="Media details refreshed")

    async def _repair_library(self, job_id: str, payload: dict[str, Any]) -> None:
        video_ids = [int(value) for value in payload.get("video_ids", [])]
        duration_mode = str(payload.get("duration_mode", "missing"))
        thumbnail_mode = str(payload.get("thumbnail_mode", "missing"))
        videos = self.database.available_videos_for_repair(video_ids or None)
        total = max(len(videos), 1)
        repaired = 0
        failures: list[str] = []
        for index, video in enumerate(videos, start=1):
            needs_duration = duration_mode == "refresh" or (
                duration_mode == "missing" and video.get("duration_seconds") is None
            )
            needs_thumbnail = thumbnail_mode == "regenerate" or (
                thumbnail_mode == "missing" and video.get("art_index") is None
                and await run_thread_job(self.resolve_thumbnail_path, video) is None
            )
            if needs_duration or needs_thumbnail:
                try:
                    await run_thread_job(
                        self._repair_video_file,
                        video,
                        duration_mode=duration_mode,
                        thumbnail_mode=thumbnail_mode,
                    )
                    repaired += 1
                except Exception as exc:  # noqa: BLE001 - report per-file failures
                    failures.append(f"{video['title']}: {type(exc).__name__}: {exc}")
            if index == len(videos) or index % 25 == 0:
                self.database.update_job(
                    job_id,
                    progress=index / total,
                    message=(
                        f"Checked {index} of {len(videos)} files; repaired {repaired}; "
                        f"failed {len(failures)}"
                    ),
                )
            await asyncio.sleep(0)
        if failures:
            samples = " | ".join(failures[:3])
            raise RuntimeError(
                f"Repaired {repaired} of {len(videos)} files; {len(failures)} failed. {samples}"
            )
        self.database.update_job(
            job_id,
            progress=0.99,
            message=f"Checked {len(videos)} files; repaired {repaired}",
        )

    def file_deletion_preview(self, videos: list[dict[str, Any]]) -> dict[str, Any]:
        reviewed = cleanup.snapshot(videos, self.config.library_dir, strict=True)
        items = []
        for video in reviewed:
            files = video["_review_files"]
            items.append({
                "id": video["id"],
                "title": video.get("display_title") or video["title"],
                "creator_name": video.get("creator_name"),
                "duration_seconds": video.get("duration_seconds"),
                "media_format": video.get("media_format"),
                "missing": not files,
                "sidecars": max(0, len(files) - 1),
                "file_size_bytes": sum(file[1] for file in files),
            })
        return {
            "items": items,
            "total_bytes": sum(item["file_size_bytes"] for item in items),
            "sidecars": sum(item["sidecars"] for item in items),
            "missing": sum(item["missing"] for item in items),
            "review_token": deletion_review_token(reviewed),
        }

    def review_deletion_token(
        self,
        videos: list[dict[str, Any]],
        *,
        context: dict[str, Any] | None = None,
    ) -> str:
        return deletion_review_token(
            cleanup.snapshot(videos, self.config.library_dir), context=context
        )

    def _delete_video_files(self, reviewed: dict[str, Any]) -> tuple[int, int]:
        video_id = int(reviewed["id"])
        current = self.database.available_videos_for_repair([video_id])
        if len(current) != 1:
            raise ValueError("A reviewed title is no longer available")
        item = cleanup.snapshot(current, self.config.library_dir, strict=True)[0]
        # Removing a sibling encoding may make a shared sidecar appear unique.
        # Only the originally approved names may be removed.
        original = {entry[0] for entry in reviewed["_review_files"]}
        if original:
            item["_review_files"] = [f for f in item["_review_files"] if f[0] in original]
        if deletion_review_token([item]) != deletion_review_token([reviewed]):
            raise ValueError(
                "A reviewed video changed during deletion. Remaining files were left alone."
            )
        deleted_files, deleted_bytes = cleanup.remove_reviewed(item["_review_files"])
        self._remove_thumbnail_cache(video_id)
        self._remove_preview_cache(video_id)
        self.database.mark_video_ignored(video_id)
        try:
            self.copies.clear(video_id)
        except (CopyError, OSError):
            # The original is gone. An inaccessible cache must not fail the whole job.
            logger.warning("Could not clear derived playback files for video %s", video_id)
        return deleted_files, deleted_bytes

    async def _delete_videos(self, job_id: str, payload: dict[str, Any]) -> None:
        ids = [int(value) for value in payload.get("video_ids", [])]
        if "video_ids" in payload:
            requested = set(ids)
            videos = self.database.available_videos_for_repair(ids)
            found = {int(video["id"]) for video in videos}
            if found != requested:
                raise ValueError(
                    "The reviewed video set changed while deletion was queued; review it again"
                )
        else:
            threshold = float(payload["max_duration_seconds"])
            videos = self.database.short_video_candidates(threshold)
        expected_review_token = str(payload.get("review_token") or "")
        if not expected_review_token:
            raise ValueError(
                "The deletion job has no review token; open a new deletion preview"
            )
        creator_id = payload.get("creator_id")
        if creator_id is not None:
            preview = self.database.creator_deletion_preview(int(creator_id))
            requested = {v["id"] for v in videos}
            if not preview or set(preview["available_video_ids"]) != requested:
                raise ValueError("The creator changed while deletion was queued. Review it again.")
            reviewed = await run_thread_job(
                cleanup.snapshot, preview["_review_videos"], self.config.library_dir
            )
            context = {
                "creator_id": int(creator_id),
                "source_ids": sorted(int(source["id"]) for source in preview["sources"]),
            }
            if deletion_review_token(reviewed, context=context) != expected_review_token:
                raise ValueError(
                    "The creator changed while deletion was queued; open the deletion preview again"
                )
            videos = [video for video in reviewed if video["id"] in requested]
        else:
            context = payload.get("review_context")
            if not isinstance(context, dict):
                context = None
            videos = await run_thread_job(cleanup.snapshot, videos, self.config.library_dir)
            if deletion_review_token(videos, context=context) != expected_review_token:
                raise ValueError(
                    "The reviewed video files changed while deletion was queued; review them again"
                )
        total = max(len(videos), 1)
        deleted_files = 0
        deleted_bytes = 0
        for index, video in enumerate(videos, start=1):
            video_id = int(video["id"])
            await self.copies.stop(video_id)
            files, size = await run_thread_job(self._delete_video_files, video)
            deleted_files += files
            deleted_bytes += size
            self.database.update_job(
                job_id,
                progress=index / total,
                message=(
                    f"Deleted {index} of {len(videos)} videos "
                    f"({deleted_files} files, {deleted_bytes} bytes)"
                ),
            )
            await asyncio.sleep(0)
        if creator_id is not None:
            result = self.database.finalize_creator_deletion(int(creator_id))
            self.database.update_job(
                job_id,
                progress=0.99,
                message=(
                    f"Deleted {len(videos)} videos; removed {result['sources_removed']} sources; "
                    f"cancelled {result['jobs_cancelled']} queued jobs"
                ),
            )
