"""Read a narrow selection of local container tags, chapters and cover art."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import selectors
import sqlite3
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Any

from .formats import INPUT_OPTIONS

MAX_RESULT = 1024 * 1024
TRACK_NUMBER = re.compile(r"0*(\d{1,5})(?:\s*/\s*\d+)?", re.ASCII)


def _read(command: list[str], timeout: float = 25) -> bytes:
    """Bound bytes as they arrive, including output from malformed media."""
    deadline = time.monotonic() + timeout
    result = bytearray()
    try:
        with subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        ) as process:
            try:
                assert process.stdout is not None
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while len(result) <= MAX_RESULT:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            return b""
                        data = process.stdout.read(65536)
                        if not data:
                            remaining = max(0, deadline - time.monotonic())
                            return (
                                bytes(result)
                                if process.wait(timeout=remaining) == 0
                                else b""
                            )
                        result.extend(data)
            finally:
                if process.poll() is None:
                    process.kill()
    except (OSError, subprocess.SubprocessError):
        return b""
    return b""


def _text(value: object, size: int = 200) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value[: size * 2].replace("\x00", " ").split())[:size]


def _number(value: object) -> int | None:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return None
    match = TRACK_NUMBER.fullmatch(str(value)[:48].strip())
    return (int(match[1]) or None) if match else None


def _seconds(value: object) -> float | None:
    if not isinstance(value, (float, str, int)) or isinstance(value, bool):
        return None
    try:
        seconds = float(value)
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    except (ValueError, OverflowError):
        return None


def _tags(record: dict) -> dict[str, str]:
    values = record.get("tags")
    if not isinstance(values, dict):
        return {}
    return {key.casefold(): _text(value) for key, value in values.items()}


def probe_local(path: Path, binary: str = "ffprobe") -> dict[str, Any]:
    raw = _read(
        [
            binary,
            "-v",
            "error",
            *INPUT_OPTIONS,
            "-show_entries",
            (
                "format=duration:format_tags=title,artist,album,album_artist,genre,date,track,disc,show,season_number,episode_sort:"
                "chapter=start_time:chapter_tags=title:stream=index,codec_type:stream_disposition=attached_pic"
            ),
            "-of",
            "json",
            str(path),
        ]
    )
    try:
        probe = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(probe, dict) or not isinstance(probe.get("format"), dict):
        return {}
    tags = _tags(probe["format"])
    fields: dict[str, Any] = {
        key: tags[key]
        for key in ("title", "artist", "album", "album_artist", "date")
        if tags.get(key)
    }
    if tags.get("show") and tags.get("episode_sort"):
        fields.update(series=tags["show"], episode_number=tags["episode_sort"])
        if tags.get("season_number"):
            fields["season_number"] = tags["season_number"]
    for key in ("track", "disc"):
        if number := _number(tags.get(key)):
            fields[key + "_number"] = number
    if genre := tags.get("genre"):
        fields["tags"] = [
            s.strip()[:100] for s in re.split("[;,]", genre) if s.strip()
        ][:12]
    if (duration := _seconds(probe["format"].get("duration"))) is not None:
        fields["duration"] = duration
    chapters = []
    for chapter in (probe.get("chapters") or [])[:500]:
        title = _tags(chapter).get("title")
        start = _seconds(chapter.get("start_time"))
        if title and start is not None:
            chapters.append({"start_time": start, "title": title})
    if chapters:
        fields["chapters"] = chapters
    for stream in probe.get("streams", []):
        if stream.get("codec_type") == "audio":
            fields.setdefault("kind", "audio")
        elif stream.get("codec_type") == "video":
            if stream.get("disposition", {}).get("attached_pic"):
                index = stream.get("index")
                if type(index) is int and 0 <= index < 32:
                    fields.setdefault("art_index", index)
            else:
                fields["kind"] = "video"
    return fields


def cover_bytes(
    path: Path,
    index: int | None,
    binary: str,
    *,
    kind: str = "",
    duration: float = 0,
) -> bytes:
    """Prefer attached artwork. Otherwise take a still or a short audio waveform."""
    options = ["-threads", "1", *INPUT_OPTIONS]
    scale = "scale=640:640:force_original_aspect_ratio=decrease,setsar=1"
    if type(index) is int and 0 <= index < 32:
        output = ["-map", f"0:{index}", "-vf", scale]
    elif kind == "video":
        seek = min(60.0, duration * 0.18)
        options.extend(["-ss", f"{seek:.3f}"])
        output = ["-map", "0:V:0", "-vf", f"{scale},thumbnail=8"]
    elif kind == "audio":
        options.extend(["-t", "24"])
        # Stable tints help distinguish tracks without album art at a glance.
        palette = (
            ("202141", "a8beff"),
            ("10303b", "8de9de"),
            ("402639", "ffbfb0"),
            ("2f2242", "d7aaff"),
            ("172843", "9bdcff"),
        )
        tint = hashlib.sha256(os.fsencode(path.name)).digest()[0] % len(palette)
        bg, ink = palette[tint]
        output = [
            "-lavfi",
            (
                f"color=c=0x{bg}:s=640x360:d=0.1[bg];"
                "[0:a:0]aresample=12000,aformat=channel_layouts=mono,"
                f"showwavespic=s=112x232:colors=0x{ink}:scale=sqrt:filter=peak,"
                "scale=560:232:flags=neighbor[wave];"
                f"[bg][wave]overlay=x=40:y=64,drawgrid=w=5:h=400:t=2:c=0x{bg}[out]"
            ),
            "-map",
            "[out]",
        ]
    else:
        return b""
    image = _read(
        [
            binary,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-filter_threads",
            "1",
            "-cpucount",
            "1",
            *options,
            "-i",
            str(path),
            *output,
            "-frames:v",
            "1",
            "-threads",
            "1",
            "-q:v",
            "3",
            "-c:v",
            "mjpeg",
            "-f",
            "image2pipe",
            "pipe:1",
        ],
        timeout=12,
    )
    return (
        image if image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9") else b""
    )


def signature(info: os.stat_result) -> str:
    return f"3:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def album_identifier(artist: str, title: str) -> str:
    key = unicodedata.normalize("NFC", f"{artist}\0{title}").casefold()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def save_album(
    conn: sqlite3.Connection,
    video_id: int,
    info: dict[str, Any],
    creator: str | None,
) -> None:
    title = _text(info.get("album"))
    if not title:
        conn.execute("DELETE FROM album_tracks WHERE video_id=?", (video_id,))
        return
    artist = (
        _text(info.get("album_artist"))
        or _text(info.get("artist"))
        or _text(creator)
        or "Unknown artist"
    )
    album_id = album_identifier(artist, title)
    year = _text(
        info.get("release_date") or info.get("date") or info.get("upload_date")
    )[:4]
    conn.execute(
        """INSERT INTO album_tracks(video_id, album_id, title, artist, year, disc, track)
           VALUES (?,?,?,?,?,?,?) ON CONFLICT(video_id) DO UPDATE SET
           album_id=excluded.album_id, title=excluded.title, artist=excluded.artist,
           year=excluded.year, disc=excluded.disc, track=excluded.track""",
        (
            video_id,
            album_id,
            title,
            artist,
            int(year) if re.fullmatch(r"[12][0-9]{3}", year) else None,
            _number(info.get("disc_number")) or 1,
            _number(info.get("track_number")),
        ),
    )
