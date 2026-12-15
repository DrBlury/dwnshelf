from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import os
import re
import signal
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .plugins import SourceAdapter, SourceAdapterError


class YtDlpError(RuntimeError):
    pass


def validate_public_url(value: str) -> str:
    url = value.strip()
    if len(url) > 4096 or any(ord(character) < 32 for character in url):
        raise ValueError("Media URLs must be shorter than 4096 characters and contain no controls")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a complete http:// or https:// media URL")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not accepted")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Media URL contains an invalid port") from exc
    host = parsed.hostname.casefold().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("Local network URLs are not accepted")
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            raise ValueError("Private or local network URLs are not accepted")
    except ValueError as exc:
        if "not accepted" in str(exc):
            raise
    return url


def validate_resolved_public_url(value: str) -> str:
    """Reject hostnames whose current DNS answers include non-public addresses."""

    url = validate_public_url(value)
    parsed = urlparse(url)
    hostname = parsed.hostname
    if hostname is None:  # Kept explicit for type checkers and defensive reuse.
        raise ValueError("Media URL hostname is missing")
    try:
        answers = socket.getaddrinfo(
            hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError("Media URL hostname could not be resolved") from exc
    addresses = {answer[4][0].split("%", 1)[0] for answer in answers if answer[4]}
    if not addresses:
        raise ValueError("Media URL hostname did not resolve to an address")
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Media URL hostname resolves to a private or local network")
    return url


def canonical_extractor(metadata: dict[str, Any]) -> str:
    """Normalize structural variants of a provider key without guessing its host."""
    value = next(
        (
            item.strip()
            for field in ("extractor_key", "extractor", "ie_key")
            if isinstance((item := metadata.get(field)), str) and item.strip()
        ),
        "generic",
    )
    # Some flat lists expose an extractor family only through the entry's ie_key.
    family = re.fullmatch(
        r"(.+?)(?:PagedVideoList|Tab|Playlist|Channel|User|Search|Album|Group|Profile)",
        value,
    )
    if family:
        value = family.group(1).rstrip(":") or value
    return value.casefold()


def media_id(entry: dict[str, Any], extractor: str) -> str | None:
    value = entry.get("id")
    if value:
        return str(value)
    for key in ("webpage_url", "original_url", "url"):
        candidate = entry.get(key)
        if not isinstance(candidate, str):
            continue
        try:
            viewkey = parse_qs(urlparse(validate_public_url(candidate)).query).get("viewkey")
        except ValueError:
            continue
        if viewkey:
            return viewkey[-1]
    return None


def thumbnail_url(metadata: dict[str, Any]) -> str | None:
    """Return the best HTTP thumbnail exposed by full or flat yt-dlp metadata."""
    direct = metadata.get("thumbnail_url") or metadata.get("thumbnail")
    if isinstance(direct, str):
        value = direct.strip()
        try:
            validate_public_url(value)
        except ValueError:
            pass
        else:
            return value
    candidates: list[str] = []
    thumbnails = metadata.get("thumbnails")
    if isinstance(thumbnails, list):
        for thumbnail in thumbnails:
            if isinstance(thumbnail, dict) and isinstance(thumbnail.get("url"), str):
                candidates.append(thumbnail["url"])
    for candidate in reversed(candidates):
        value = candidate.strip()
        try:
            validate_public_url(value)
        except ValueError:
            pass
        else:
            return value
    return None


_CREATOR_PATHS = frozenset({
    "channel", "channels", "user", "users", "c", "profile", "profiles",
    "creators", "authors", "studios", "creator", "uploaded-videos", "videos",
})


def is_creator_url(url: str) -> bool:
    """Only path components can identify a creator, never a URL embedded in a query."""
    parts = urlparse(url).path.casefold().split("/")
    return any(part.startswith("@") for part in parts) or any(
        part in _CREATOR_PATHS for part in parts[:-1]
    )


def source_kind(url: str, metadata: dict[str, Any]) -> str:
    if metadata.get("_type") not in {"playlist", "multi_video"}:
        return "video"
    playlist_id = str(metadata.get("playlist_id") or metadata.get("id") or "")
    if is_creator_url(url):
        return "channel"
    if playlist_id.startswith(("UU", "UULF", "UUSH", "UULP")):
        return "channel"
    return "playlist"


def creator_fields(metadata: dict[str, Any]) -> tuple[str, str | None]:
    name = str(
        metadata.get("channel")
        or metadata.get("uploader")
        or metadata.get("creator")
        or metadata.get("artist")
        or "Unknown creator"
    )
    external_id = metadata.get("channel_id") or metadata.get("uploader_id")
    return name, str(external_id) if external_id else None


@dataclass(slots=True)
class ProbeResult:
    url: str
    kind: str
    metadata: dict[str, Any]
    entries: list[dict[str, Any]]
    complete: bool = True


ProgressCallback = Callable[[float, str], Awaitable[None]]


class YtDlpClient:
    def __init__(
        self,
        binary: str,
        data_dir: Path,
        max_probe_entries: int = 10_000,
        cookie_file: Path | None = None,
        source_adapters: tuple[SourceAdapter, ...] = (),
        download_stall_seconds: float = 900,
    ):
        self.binary = binary
        self.data_dir = data_dir
        self.max_probe_entries = max_probe_entries
        self.cookie_file = cookie_file
        self.source_adapters = source_adapters
        self.download_stall_seconds = download_stall_seconds

    @staticmethod
    def _spawn_options() -> dict[str, bool]:
        return {"start_new_session": True} if os.name == "posix" else {}

    @staticmethod
    async def _stop_process(process: asyncio.subprocess.Process) -> None:
        async def drain(stream: asyncio.StreamReader) -> None:
            while await stream.read(64 * 1024):
                pass

        drains = [
            asyncio.create_task(drain(stream))
            for stream in (process.stdout, process.stderr)
            if stream is not None
        ]
        drained = asyncio.gather(*drains, return_exceptions=True)
        try:
            with contextlib.suppress(ProcessLookupError):
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGTERM)
                elif process.returncode is None:
                    process.terminate()
            try:
                async with asyncio.timeout(5):
                    await process.wait()
                    await asyncio.shield(drained)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    elif process.returncode is None:
                        process.kill()
                # Readers must keep draining while waiting for process exit;
                # asyncio's wait() can otherwise deadlock on full pipe buffers.
                await process.wait()
        finally:
            for task in drains:
                if not task.done():
                    task.cancel()
            await drained

    @staticmethod
    async def _read_limited(
        stream: asyncio.StreamReader,
        *,
        limit: int,
        label: str,
    ) -> bytes:
        chunks: list[bytes] = []
        size = 0
        while chunk := await stream.read(64 * 1024):
            size += len(chunk)
            if size > limit:
                raise YtDlpError(f"yt-dlp {label} exceeded the {limit // (1024 * 1024)} MB limit")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _validated_network_url(self, value: str) -> str:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(validate_resolved_public_url, value), timeout=10
            )
        except TimeoutError as exc:
            raise YtDlpError("Media URL hostname resolution timed out") from exc
        except ValueError as exc:
            raise YtDlpError(str(exc)) from exc

    def _authentication_arguments(self) -> list[str]:
        if self.cookie_file and self.cookie_file.is_file():
            return ["--cookies", str(self.cookie_file)]
        return []

    async def _run(self, arguments: list[str], timeout: float) -> tuple[str, str]:
        readers: list[asyncio.Task[bytes]] = []
        try:
            process = await asyncio.create_subprocess_exec(
                self.binary,
                *arguments,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **self._spawn_options(),
            )
        except FileNotFoundError as exc:
            raise YtDlpError(f"yt-dlp executable was not found: {self.binary}") from exc
        try:
            stdout_stream = process.stdout
            stderr_stream = process.stderr
            if stdout_stream is None or stderr_stream is None:
                raise YtDlpError("yt-dlp output streams were not created")
            stdout_task = asyncio.create_task(
                self._read_limited(
                    stdout_stream, limit=64 * 1024 * 1024, label="metadata output"
                )
            )
            stderr_task = asyncio.create_task(
                self._read_limited(
                    stderr_stream, limit=2 * 1024 * 1024, label="error output"
                )
            )
            readers = [stdout_task, stderr_task]
            # Closing stdout/stderr does not mean the child has exited. Include
            # process.wait() in the same deadline, and keep ownership of readers
            # when one fails before the other has finished.
            async with asyncio.timeout(timeout):
                stdout_bytes, stderr_bytes = await asyncio.gather(*readers)
                await process.wait()
        except BaseException as exc:
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            await self._stop_process(process)
            if isinstance(exc, TimeoutError):
                raise YtDlpError(
                    f"yt-dlp exceeded the {int(timeout)} second time limit"
                ) from exc
            raise
        finally:
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            if readers:
                await asyncio.gather(*readers, return_exceptions=True)
        stdout = stdout_bytes.decode("utf-8", errors="replace")
        stderr = stderr_bytes.decode("utf-8", errors="replace")
        if process.returncode != 0:
            message = stderr.strip().splitlines()[-1] if stderr.strip() else "yt-dlp failed"
            raise YtDlpError(message)
        return stdout, stderr

    async def probe(self, url_value: str) -> ProbeResult:
        url = validate_public_url(url_value)
        for adapter in self.source_adapters:
            if not adapter.supports(url):
                continue
            try:
                adapted = await adapter.probe(url, self.max_probe_entries)
            except SourceAdapterError as exc:
                raise YtDlpError(str(exc)) from exc
            return ProbeResult(
                url=adapted.url,
                kind=adapted.kind,
                metadata=adapted.metadata,
                entries=adapted.entries,
                complete=adapted.complete,
            )
        url = await self._validated_network_url(url)
        stdout, _ = await self._run(
            [
                "--ignore-config",
                "--dump-single-json",
                "--flat-playlist",
                "--skip-download",
                "--no-warnings",
                "--playlist-end",
                str(self.max_probe_entries),
            ]
            + self._authentication_arguments()
            + [url],
            timeout=300,
        )
        try:
            metadata = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise YtDlpError("yt-dlp returned metadata that could not be parsed") from exc
        if not isinstance(metadata, dict):
            raise YtDlpError("yt-dlp did not return a media object")
        kind = source_kind(url, metadata)
        entries = metadata.get("entries") if kind != "video" else [metadata]
        clean_entries = [entry for entry in (entries or []) if isinstance(entry, dict)]
        complete = kind == "video" or (
            isinstance(entries, list)
            and len(entries) == len(clean_entries)
            and len(clean_entries) < self.max_probe_entries
        )
        return ProbeResult(
            url=url, kind=kind, metadata=metadata, entries=clean_entries,
            complete=complete,
        )

    async def video_metadata(self, url_value: str) -> dict[str, Any]:
        """Read full metadata for one video without downloading its media."""
        url = await self._validated_network_url(url_value)
        stdout, _ = await self._run(
            [
                "--ignore-config",
                "--dump-single-json",
                "--no-playlist",
                "--skip-download",
                "--no-warnings",
            ]
            + self._authentication_arguments()
            + [url],
            timeout=120,
        )
        try:
            metadata = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise YtDlpError("yt-dlp returned metadata that could not be parsed") from exc
        if not isinstance(metadata, dict):
            raise YtDlpError("yt-dlp did not return a media object")
        return metadata

    async def download(
        self,
        *,
        url: str,
        destination: Path,
        download_format: str,
        write_subtitles: bool,
        progress: ProgressCallback,
        referer: str | None = None,
        metadata_overrides: dict[str, Any] | None = None,
    ) -> Path:
        destination.mkdir(parents=True, exist_ok=True)
        url = await self._validated_network_url(url)
        if referer:
            referer = await self._validated_network_url(referer)
        output_template = str(destination / "%(title).180B [%(id)s].%(ext)s")
        arguments = [
            "--ignore-config",
            "--no-playlist",
            "--continue",
            "--no-overwrites",
            "--newline",
            "--format",
            download_format,
            "--merge-output-format",
            "mp4",
            "--write-info-json",
            "--write-description",
            "--write-thumbnail",
            "--embed-metadata",
            "--embed-thumbnail",
            "--output",
            output_template,
            "--progress-template",
            "download:__DWNSHELF_PROGRESS__%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "--print",
            "after_move:__DWNSHELF_FILE__%(filepath)s",
        ]
        if write_subtitles:
            arguments.extend(["--write-subs", "--write-auto-subs", "--sub-langs", "all,-live_chat", "--embed-subs"])
        if referer:
            arguments.extend(["--referer", referer])
        for field in ("title", "id"):
            value = (metadata_overrides or {}).get(field)
            if isinstance(value, str) and value:
                literal = value.replace("%", "%%").replace(":", r"\:")
                arguments.extend(["--parse-metadata", f"{literal}:%({field})s"])
        arguments.extend(self._authentication_arguments())
        arguments.append(url)

        try:
            process = await asyncio.create_subprocess_exec(
                self.binary,
                *arguments,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                **self._spawn_options(),
            )
        except FileNotFoundError as exc:
            raise YtDlpError(f"yt-dlp executable was not found: {self.binary}") from exc

        stdout_stream = process.stdout
        if stdout_stream is None:
            await self._stop_process(process)
            raise YtDlpError("yt-dlp output stream was not created")
        final_path: Path | None = None
        tail: list[str] = []
        percent_pattern = re.compile(r"([0-9]+(?:\.[0-9]+)?)%")
        try:
            while True:
                try:
                    raw_line = await asyncio.wait_for(
                        stdout_stream.readline(), timeout=self.download_stall_seconds
                    )
                except TimeoutError as exc:
                    raise YtDlpError(
                        f"yt-dlp produced no download progress for {int(self.download_stall_seconds)} seconds"
                    ) from exc
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                tail.append(line[:8000])
                tail = tail[-20:]
                if line.startswith("__DWNSHELF_FILE__"):
                    final_path = Path(line.removeprefix("__DWNSHELF_FILE__")).resolve()
                elif line.startswith("__DWNSHELF_PROGRESS__"):
                    display = line.removeprefix("__DWNSHELF_PROGRESS__")
                    match = percent_pattern.search(display)
                    ratio = float(match.group(1)) / 100 if match else 0
                    await progress(ratio, display.replace("|", " · "))
            try:
                return_code = await asyncio.wait_for(
                    process.wait(), timeout=self.download_stall_seconds
                )
            except TimeoutError as exc:
                raise YtDlpError("yt-dlp did not exit after closing its output") from exc
        except asyncio.CancelledError:
            await self._stop_process(process)
            raise
        except Exception:
            await self._stop_process(process)
            raise
        if return_code != 0:
            raise YtDlpError(tail[-1] if tail else f"yt-dlp exited with code {return_code}")
        if final_path is None or not final_path.is_file():
            raise YtDlpError("Download finished without producing a media file")
        try:
            final_path.relative_to(destination.resolve())
        except ValueError as exc:
            raise YtDlpError("yt-dlp returned a file outside the creator directory") from exc
        self._overlay_info_json(final_path, metadata_overrides)
        return final_path

    @staticmethod
    def _overlay_info_json(
        media_path: Path,
        metadata_overrides: dict[str, Any] | None,
    ) -> None:
        if not metadata_overrides:
            return
        info_path = media_path.with_name(f"{media_path.stem}.info.json")
        if not info_path.is_file():
            return
        try:
            if info_path.stat().st_size > 16 * 1024 * 1024:
                raise YtDlpError("Downloaded metadata sidecar exceeds the 16 MB limit")
            metadata = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise YtDlpError("Downloaded metadata sidecar could not be updated") from exc
        if not isinstance(metadata, dict):
            raise YtDlpError("Downloaded metadata sidecar is not a media object")
        allowed = {
            "id", "title", "extractor", "extractor_key", "webpage_url",
            "original_url", "uploader", "uploader_id", "channel", "channel_id",
            "thumbnail", "description", "upload_date",
        }
        metadata.update(
            {
                key: value
                for key, value in metadata_overrides.items()
                if key in allowed and value is not None
            }
        )
        temporary_path = info_path.with_name(f".{info_path.name}.tmp")
        try:
            temporary_path.write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temporary_path.replace(info_path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                temporary_path.unlink()
            raise YtDlpError("Downloaded metadata sidecar could not be updated") from exc
