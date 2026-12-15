"""Explicit browser playback copies. Keep originals and the download worker independent."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import shutil
import stat
import tempfile
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .background import run_thread_job
from .config import Config
from .db import Database
from .formats import INPUT_OPTIONS

logger = logging.getLogger(__name__)

COPY_FILE = re.compile(r"v(\d+)-[0-9a-f]{24}\.media")
SPACE_RESERVE = 256 * 1024**2


class CopyError(Exception):
    """A message suitable for the playback UI, with no tool output or file paths."""


@dataclass(frozen=True)
class LocalMedia:
    id: int
    title: str
    path: Path
    size: int
    key: str


async def _terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    if process.stdout is not None:
        # A piped process may still be waiting for its full output buffer to drain.
        await process.stdout.read()
    if process.returncode is None:
        await process.wait()


async def read_output(*command: str, limit: int, timeout: int) -> bytes:
    """Bound tool output before parsing, including tags and subtitle text."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        async with asyncio.timeout(timeout):
            output = bytearray()
            while chunk := await process.stdout.read(65536):
                output.extend(chunk)
                if len(output) > limit:
                    raise ValueError("Media output too large")
            if await process.wait():
                raise ValueError("Could not read media")
            return bytes(output)
    finally:
        await _terminate(process)


def _playback_tracks(streams: list[dict], media_type: str) -> list[dict]:
    tracks = []
    for stream in streams:
        if stream.get("codec_type") != media_type:
            continue
        index = stream.get("index")
        if type(index) is not int or not 0 <= index < 32:
            continue
        tags = stream.get("tags", {})
        language = tags.get("language", "und").replace("_", "-")
        if not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,3}", language):
            language = "und"
        flags = stream.get("disposition", {})
        kinds = [
            label
            for flag, label in (
                ("forced", "forced"),
                ("hearing_impaired", "SDH"),
                ("visual_impaired", "description"),
                ("comment", "commentary"),
            )
            if flags.get(flag)
        ]
        codec = stream.get("codec_name", "unknown")
        track = {
            "index": index,
            "language": language,
            "kind": " · ".join(kinds),
            "format": codec.upper(),
            "default": bool(flags.get("default")),
        }
        if media_type == "subtitle":
            # Bitmap subtitles would require OCR or burning into the picture.
            track.update(
                key=f"embedded-{index}",
                supported=codec
                in {
                    "subrip",
                    "mov_text",
                    "webvtt",
                    "ass",
                    "ssa",
                    "text",
                    "microdvd",
                    "sami",
                    "realtext",
                    "subviewer",
                    "mpl2",
                    "jacosub",
                },
            )
        else:
            track["channels"] = stream.get("channels")
        tracks.append(track)
    return tracks


async def _probe(binary: str, path: Path) -> dict[str, Any]:
    raw = await read_output(
        binary,
        "-v",
        "error",
        *INPUT_OPTIONS,
        "-show_entries",
        "stream=index,codec_type,codec_name,width,height,channels:stream_tags=language:"
        "stream_disposition=attached_pic,default,forced,hearing_impaired,visual_impaired,comment:"
        "format=duration",
        "-of",
        "json",
        str(path),
        limit=256 * 1024,
        timeout=12,
    )
    info = json.loads(raw)
    streams = info.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        {},
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    duration = float(info.get("format", {}).get("duration") or 0)
    return {
        "duration": duration if math.isfinite(duration) and duration > 0 else None,
        "video": video.get("codec_name"),
        "width": video.get("width"),
        "height": video.get("height"),
        "audio": audio.get("codec_name"),
        "channels": audio.get("channels"),
        "audio_tracks": _playback_tracks(streams, "audio"),
        "subtitles": _playback_tracks(streams, "subtitle"),
    }


class BrowserCopies:
    """One explicit, cancellable conversion per server, outside the sync queue."""

    def __init__(
        self,
        config: Config,
        db: Database,
        resolve_path: Callable[[dict[str, Any]], Path],
    ):
        self.config = config
        self.db = db
        self.resolve_path = resolve_path
        self.root = config.data_dir / "playback-cache"
        self.limit = config.playback_cache_max_bytes
        self._task: asyncio.Task | None = None
        self.active: LocalMedia | None = None
        self.progress = 0.0
        self.failure: tuple[str, str] | None = None
        self._probes = asyncio.Semaphore(2)
        self._inspections: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._clearing = False

    def source(self, video_id: int) -> LocalMedia:
        row = self.db.get_video(video_id)
        if not row or row.get("status") != "available":
            raise CopyError("This video is no longer available.")
        try:
            path = self.resolve_path(row)
            stats = path.stat()
        except (ValueError, OSError, RuntimeError) as exc:
            raise CopyError("The original file is missing or inaccessible.") from exc
        identity = (
            path,
            stats.st_dev,
            stats.st_ino,
            stats.st_size,
            stats.st_mtime_ns,
            stats.st_ctime_ns,
        )
        signature = hashlib.sha256(repr(identity).encode()).hexdigest()[:24]
        return LocalMedia(
            video_id,
            row.get("display_title") or row["title"],
            path,
            stats.st_size,
            f"v{video_id}-{signature}",
        )

    def _root(self) -> Path:
        try:
            if (
                self.root.is_symlink()
                or self.root.resolve().parent != self.config.data_dir.resolve()
                or (self.root.exists() and not self.root.is_dir())
            ):
                raise CopyError("The playback cache directory is unavailable.")
        except (OSError, RuntimeError) as exc:
            raise CopyError("The playback cache directory is unavailable.") from exc
        return self.root

    def _files(self, video_id: int | None = None) -> list[Path]:
        root = self._root()
        if not root.is_dir():
            return []
        return [
            path
            for path in root.iterdir()
            if (match := COPY_FILE.fullmatch(path.name))
            and (video_id is None or int(match[1]) == video_id)
            and not path.is_symlink()
            and path.is_file()
        ]

    def _usage(self) -> tuple[int, int]:
        size = count = 0
        for path in self._files():
            with suppress(FileNotFoundError):
                size += path.stat().st_size
                count += 1
        return count, size

    def clear(self, video_id: int | None = None) -> None:
        for path in self._files(video_id):
            path.unlink(missing_ok=True)

    def _ready(self, source: LocalMedia) -> tuple[Path, int] | None:
        if not self.limit:
            return None
        path = self._root() / f"{source.key}.media"
        try:
            attrs = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise CopyError("The playback cache is inaccessible.") from exc
        if stat.S_ISREG(attrs.st_mode) and attrs.st_size:
            return path, attrs.st_size
        return None

    def ready_path(self, source: LocalMedia) -> Path | None:
        entry = self._ready(source)
        return entry[0] if entry else None

    async def summary(self, *, usage: bool = True) -> dict[str, Any]:
        # Activity polls progress frequently. Only Settings needs a disk scan.
        result: dict[str, Any] = {}
        if usage:
            try:
                count, size = await asyncio.to_thread(self._usage)
                result.update(files=count, bytes=size, limit_bytes=self.limit)
            except (OSError, CopyError):
                result.update(
                    files=0, bytes=0, limit_bytes=self.limit, unavailable=True
                )
        return {
            **result,
            "active": {
                "id": self.active.id,
                "title": self.active.title,
                "progress": self.progress,
            }
            if self.active
            else None,
        }

    async def inspect(self, source: LocalMedia) -> dict[str, Any]:
        async with self._probes:
            if source.key in self._inspections:
                self._inspections.move_to_end(source.key)
                return self._inspections[source.key]
            try:
                info = await _probe(self.config.ffprobe_binary, source.path)
            except (OSError, ValueError, TimeoutError) as exc:
                raise CopyError(
                    "Media details could not be read. Check the file and FFprobe."
                ) from exc
            self._inspections[source.key] = info
            if len(self._inspections) > 64:
                self._inspections.popitem(last=False)
            return info

    def status(self, source: LocalMedia) -> dict[str, Any]:
        result = {
            "status": "idle" if self.limit else "disabled",
            "bytes": source.size,
            "extension": source.path.suffix[1:12].lower(),
        }
        if self.active and self.active.key == source.key:
            result.update(status="preparing", progress=self.progress)
            return result
        try:
            if entry := self._ready(source):
                result.update(status="ready", copy_bytes=entry[1])
            elif self.failure and self.failure[0] == source.key:
                result.update(status="failed", message=self.failure[1])
        except CopyError as exc:
            result.update(status="unavailable", message=str(exc))
        return result

    async def clear_all(self) -> None:
        if self.active or self._clearing:
            raise CopyError("Wait for the current operation to finish first.")
        self._clearing = True
        try:
            await run_thread_job(self.clear)
        except OSError as exc:
            raise CopyError("Could not clear the playback cache.") from exc
        finally:
            self._clearing = False

    async def prepare(self, source: LocalMedia) -> dict[str, Any]:
        if self._clearing:
            raise CopyError("The cache is being cleared. Please try again.")
        if not self.limit:
            raise CopyError("Browser copies are disabled on this server.")
        if self.active and self.active.key != source.key:
            raise CopyError(
                "Another browser copy is in progress. Try again when it finishes."
            )
        if not self.active and not self.ready_path(source):
            self.active = source
            self.failure = None
            self.progress = 0
            self._task = asyncio.create_task(self._run(source), name="browser-copy")
        return self.status(source)

    async def stop(self, video_id: int | None = None) -> None:
        if (
            self._task
            and self.active
            and (video_id is None or self.active.id == video_id)
        ):
            task = self._task
            if not task.cancelling():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.shield(task)
            if not task.done():
                raise asyncio.CancelledError
            # A task cancelled before the first coroutine step has no finally block.
            if self._task is task:
                self.active = None
                self._task = None

    def _budget(self, source: LocalMedia) -> int:
        root = self._root()
        root.mkdir(parents=True, exist_ok=True)
        for previous in self._files(source.id):
            if previous.stem != source.key:
                previous.unlink(missing_ok=True)
        # A previous interrupted encode cannot be a valid, playable copy.
        for partial in root.glob(".encoding-*.part"):
            if not partial.is_symlink() and partial.is_file():
                partial.unlink(missing_ok=True)
        _, used = self._usage()
        budget = min(self.limit - used, shutil.disk_usage(root).free - SPACE_RESERVE)
        if budget < 8 * 1024**2:
            raise CopyError(
                "Not enough space. Clear browser copies in Settings and try again."
            )
        return budget

    async def _run(self, source: LocalMedia) -> None:
        partial: Path | None = None
        try:
            tracks = await self.inspect(source)
            duration = tracks["duration"]
            if not duration or not (tracks["video"] or tracks["audio"]):
                raise CopyError(
                    "A playable audio or video track with a known length is required."
                )
            budget = await run_thread_job(self._budget, source)
            with tempfile.NamedTemporaryFile(
                dir=self._root(), prefix=".encoding-", suffix=".part", delete=False
            ) as handle:
                partial = Path(handle.name)
            await self._encode(source.path, partial, duration, budget)
            if partial.stat().st_size >= budget:
                raise CopyError(
                    "Copy exceeds the storage budget. Clear browser copies in Settings."
                )
            check = await _probe(self.config.ffprobe_binary, partial)
            if (
                not check["duration"]
                or abs(check["duration"] - duration)
                > max(0.35, min(2, duration * 0.01))
                or (tracks["video"] and check["video"] != "h264")
                or (tracks["audio"] and check["audio"] != "aac")
            ):
                raise CopyError("This file did not produce a complete browser copy.")
            # Never serve a partial encode or attach it to a replaced or deleted video.
            current = await asyncio.to_thread(self.source, source.id)
            if source.key != current.key:
                raise CopyError(
                    "The original file changed during preparation. Try again."
                )
            os.replace(partial, self._root() / f"{source.key}.media")
        except CopyError as exc:
            self.failure = source.key, str(exc)
        except TimeoutError:
            self.failure = (
                source.key,
                "Preparation timed out. Try again or save the original file.",
            )
        except (OSError, ValueError, RuntimeError):
            self.failure = (
                source.key,
                "Could not prepare this file. Check FFmpeg and storage.",
            )
        except Exception:
            logger.exception("Unexpected browser copy failure for video %s", source.id)
            self.failure = source.key, "Preparation failed. Please try again."
        finally:
            self.active = None
            self._task = None
            if partial:
                with suppress(OSError):
                    partial.unlink(missing_ok=True)

    async def _encode(
        self, source: Path, target: Path, duration: float, budget: int
    ) -> None:
        # At most 720p, never upscale, and keep the first audio track if present.
        scale = (
            "scale=w='max(2,trunc(min(iw,min(1280,720*dar))/2)*2)':"
            "h='max(2,trunc(ow/dar/2)*2)',setsar=1,format=yuv420p"
        )
        process = await asyncio.create_subprocess_exec(
            self.config.ffmpeg_binary,
            "-y",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-progress",
            "pipe:1",
            "-nostats",
            "-filter_threads",
            "1",
            *INPUT_OPTIONS,
            "-threads",
            "2",
            "-i",
            str(source),
            "-map",
            "0:V:0?",
            "-map",
            "0:a:0?",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-vf",
            scale,
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-maxrate",
            "4M",
            "-bufsize",
            "8M",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-fs",
            str(budget),
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(target),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert process.stdout is not None
            async with asyncio.timeout(4 * 60 * 60):
                while line := await asyncio.wait_for(
                    process.stdout.readline(), timeout=120
                ):
                    key, _, value = line.partition(b"=")
                    if key == b"out_time_us" and value.strip().isdigit():
                        self.progress = min(0.99, int(value) / 1_000_000 / duration)
                if await process.wait():
                    raise CopyError(
                        "FFmpeg could not prepare this file. Save the original to play it locally."
                    )
        finally:
            await _terminate(process)
