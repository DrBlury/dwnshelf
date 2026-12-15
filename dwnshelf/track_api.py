"""Playback tracks and per-viewer preferences for the current original."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Callable
from typing import Annotated

import anyio
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .catalog_api import CatalogId
from .compatibility import BrowserCopies, CopyError, LocalMedia, _terminate, read_output
from .formats import INPUT_OPTIONS
from .subtitles import MAX_CAPTION_BYTES, find_tracks, read_track

PRIVATE = {"Cache-Control": "private, no-store"}
SubtitleKey = Annotated[
    str, Field(pattern=r"^(?:[a-f0-9]{20}|embedded-[0-9]{1,2}|local-[a-f0-9]{32})$")
]
AudioKey = Annotated[str, Field(pattern=r"^(?:[0-9]|[12][0-9]|3[01])?$")]
Offset = Annotated[int, Field(ge=-60000, le=60000)]
Percent = Annotated[int, Field(ge=0, le=100)]


class CaptionStyle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    x: Percent
    y: Percent
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    background: bool
    pinyin: bool


class TrackPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    scope: str = Field(pattern=r"^[a-f0-9]{32}$")
    audio: AudioKey
    audio_offsets: dict[AudioKey, Offset] = Field(max_length=33)
    shown: bool
    primary: SubtitleKey | None
    secondary: SubtitleKey | None
    offsets: dict[SubtitleKey, Offset] = Field(max_length=80)
    primary_style: CaptionStyle
    secondary_style: CaptionStyle


def track_scope(viewer: str, source: LocalMedia) -> str:
    # Also namespaces local browser files without disclosing the viewer ID.
    return hashlib.sha256(f"{viewer}/{source.key}".encode()).hexdigest()[:32]


def install_tracks(app: FastAPI, viewer_key: Callable[[Request], str]) -> None:
    copies: BrowserCopies = app.state.service.copies
    config = app.state.config
    extractions = asyncio.Semaphore(2)
    streams = asyncio.Semaphore(4)

    async def original(video_id: int) -> LocalMedia:
        try:
            return await asyncio.to_thread(copies.source, video_id)
        except CopyError as exc:
            raise HTTPException(404, "Media unavailable") from exc

    async def sidecars(source: LocalMedia):
        return await asyncio.to_thread(
            find_tracks, str(source.path), config.library_dir
        )

    @app.get("/api/videos/{video_id}/tracks")
    async def tracks(
        request: Request, video_id: CatalogId, include_audio: bool = False
    ) -> list[dict] | dict:
        source = await original(video_id)
        subtitles = [track.public() for track in await sidecars(source)]
        # Even a damaged or unrecognised container can have usable sidecars.
        try:
            info = await copies.inspect(source)
        except CopyError:
            info = {}
        subtitles.extend(info.get("subtitles", []))
        if not include_audio:
            return subtitles
        viewer = viewer_key(request)
        scope = track_scope(viewer, source)
        preferences = await asyncio.to_thread(
            app.state.database.track_preferences, viewer, video_id, scope
        )
        return {
            "scope": scope,
            "preferences": preferences,
            "subtitles": subtitles,
            "audio": info.get("audio_tracks", []),
            "inspected": bool(info),
        }

    @app.put("/api/videos/{video_id}/track-preferences")
    async def save_preferences(
        request: Request, video_id: CatalogId, body: TrackPreferences
    ) -> dict[str, bool]:
        viewer = viewer_key(request)
        if body.scope != track_scope(viewer, await original(video_id)):
            raise HTTPException(409, "The video changed. Reopen it to update tracks.")
        if not await asyncio.to_thread(
            app.state.database.save_track_preferences,
            viewer,
            video_id,
            body.scope,
            body.model_dump(exclude={"scope"}),
        ):
            raise HTTPException(404, "Media unavailable")
        return {"saved": True}

    @app.get("/api/videos/{video_id}/tracks/{key}")
    async def caption(video_id: CatalogId, key: str) -> Response:
        source = await original(video_id)
        try:
            if key.startswith("embedded-"):
                info = await copies.inspect(source)
                selected = next(
                    (
                        t
                        for t in info["subtitles"]
                        if t["key"] == key and t["supported"]
                    ),
                    None,
                )
                if not selected:
                    raise HTTPException(404, "Subtitle track not found")
                async with extractions:
                    data = await read_output(
                        config.ffmpeg_binary,
                        "-nostdin",
                        "-v",
                        "error",
                        *INPUT_OPTIONS,
                        "-i",
                        str(source.path),
                        "-map",
                        f"0:{selected['index']}",
                        "-map_metadata",
                        "-1",
                        "-c:s",
                        "webvtt",
                        "-f",
                        "webvtt",
                        "pipe:1",
                        limit=MAX_CAPTION_BYTES,
                        timeout=60,
                    )
                text = data.decode("utf-8")
                if not text.startswith("WEBVTT") or "-->" not in text:
                    raise ValueError("Empty subtitle track")
            else:
                track = next((t for t in await sidecars(source) if t.key == key), None)
                if not track:
                    raise HTTPException(404, "Subtitle track not found")
                text = await asyncio.to_thread(read_track, track)
        except (OSError, ValueError, TimeoutError, CopyError) as exc:
            raise HTTPException(422, "Unable to read this subtitle track") from exc
        return Response(text, media_type="text/vtt", headers=PRIVATE)

    async def audio_bytes(
        source: LocalMedia, index: int, start: float
    ) -> AsyncIterator[bytes]:
        # A seek starts a fresh audio-only stream. No video transcode, temp
        # files or writes to the shared browser-copy cache are needed.
        async with streams:
            process = await asyncio.create_subprocess_exec(
                config.ffmpeg_binary,
                "-nostdin",
                "-v",
                "error",
                *INPUT_OPTIONS,
                "-ss",
                f"{start:.3f}",
                "-threads",
                "1",
                "-i",
                str(source.path),
                "-map",
                f"0:{index}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-af",
                "aresample=async=1:first_pts=0",
                "-ac",
                "2",
                "-ar",
                "48000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-write_xing",
                "0",
                "-f",
                "mp3",
                "pipe:1",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                assert process.stdout is not None
                while chunk := await asyncio.wait_for(process.stdout.read(32768), 30):
                    yield chunk
            finally:
                # The browser cancels its request on seek, switch or close.
                with anyio.CancelScope(shield=True):
                    await _terminate(process)

    @app.get("/api/videos/{video_id}/audio/{index}")
    async def audio(
        video_id: CatalogId, index: int, start: float = Query(0, ge=0, le=7 * 86400)
    ) -> StreamingResponse:
        source = await original(video_id)
        info = await copies.inspect(source)
        if not any(track["index"] == index for track in info["audio_tracks"]):
            raise HTTPException(404, "Audio track not found")
        if streams.locked():
            raise HTTPException(503, "All audio streams are busy")
        return StreamingResponse(
            audio_bytes(source, index, start),
            media_type="audio/mpeg",
            headers={**PRIVATE, "Accept-Ranges": "none", "X-Accel-Buffering": "no"},
        )
