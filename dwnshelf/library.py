from __future__ import annotations

import json
import math
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .db import Database
from .episodes import episode
from .formats import FORMAT_GROUPS, MEDIA_EXTENSIONS
from .media_tags import probe_local, signature
from .ytdlp import canonical_extractor, validate_public_url

ID_AT_END = re.compile(r"\[([A-Za-z0-9_-]{6,})\]\s*$")
THUMBNAIL_SUFFIXES = (
    ".thumbnail.jpg", "-thumb.jpg", ".thumb.jpg", "-poster.jpg",
    ".jpg", ".jpeg", ".png", ".webp",
)
MAX_SIDECAR_BYTES = 16 * 1024 * 1024


def _safe_remote_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return validate_public_url(value)
    except ValueError:
        return None


def _metadata_text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def _metadata_identifier(value: object) -> str | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return _metadata_text(value)


def _metadata_duration(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        duration = float(value)
        return duration if math.isfinite(duration) and duration >= 0 else None
    except (ValueError, OverflowError):
        return None


def chapter_list(value: object, duration: float | None = None) -> list[dict[str, Any]]:
    """Keep only labeled cue points. Reject malformed or duplicate timestamps."""
    if not isinstance(value, list):
        return []
    chapters: dict[float, str] = {}
    for chapter in value[:1000]:
        if not isinstance(chapter, dict):
            continue
        start = _metadata_duration(chapter.get("start_time"))
        title = _metadata_text(chapter.get("title"))
        if start is None or start >= (duration or 7 * 86400) or not title:
            continue
        chapters.setdefault(start, title[:200])
    return [{"start_time": t, "title": chapters[t]} for t in sorted(chapters)[:500]]


def catalog_fields(
    info: dict[str, Any], *, path: Path | None = None, root: Path | None = None,
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        key: [value for value in info[key] if isinstance(value, str)]
        for key in ("tags", "categories")
        if isinstance(info.get(key), list)
    }
    if isinstance(info.get("chapters"), list):
        fields["chapters"] = chapter_list(info["chapters"])
    if item := episode(info, path=path, root=root):
        fields.update(series=item["title"], season_number=item["season"], episode_number=item["number"])
    if _metadata_text(info.get("album")):
        for key in ("album", "album_artist", "artist", "track_number", "disc_number", "release_date", "date", "upload_date"):
            if value := _metadata_identifier(info.get(key)):
                fields[key] = value[:200]
    return fields


def _canonical_extractor(value: object) -> str:
    return canonical_extractor({"extractor": _metadata_text(value)})


def _title_from_filename(path: Path) -> tuple[str, str | None]:
    match = ID_AT_END.search(path.stem)
    media_id = match.group(1) if match else None
    title = ID_AT_END.sub("", path.stem).strip(" ._-") or path.stem
    return title, media_id


def _creator_from_path(path: Path, root: Path) -> str:
    try:
        relative = path.relative_to(root)
        if len(relative.parts) > 1:
            return relative.parts[0]
    except ValueError:
        pass
    return path.parent.name or "Unknown creator"


def find_local_thumbnail(media_path: Path, *, library_root: Path | None = None) -> Path | None:
    for suffix in THUMBNAIL_SUFFIXES:
        candidate = media_path.with_name(f"{media_path.stem}{suffix}")
        if candidate.is_file() and (
            library_root is None or candidate.resolve().is_relative_to(library_root.resolve())
        ):
            return candidate
    if media_path.suffix.lower().lstrip(".") in FORMAT_GROUPS["audio"]:
        root = (library_root or media_path.parent).resolve()
        for name in ("cover.jpg", "folder.jpg", "Cover.jpg", "Folder.jpg", "cover.png", "cover.webp"):
            candidate = media_path.parent / name
            if candidate.is_file() and not candidate.is_symlink() and candidate.resolve().is_relative_to(root):
                return candidate
    return None


def probe_duration(media_path: Path, ffprobe_binary: str = "ffprobe") -> float | None:
    try:
        result = subprocess.run(
            [
                ffprobe_binary,
                "-v", "error",
                "-protocol_whitelist", "file,pipe",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return _metadata_duration(result.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def probe_stream_types(media_path: Path, ffprobe_binary: str = "ffprobe") -> set[str]:
    """Return the audio/video stream types ffprobe can read from a media file."""
    try:
        result = subprocess.run(
            [
                ffprobe_binary,
                "-v", "error",
                "-protocol_whitelist", "file,pipe",
                "-show_entries", "stream=codec_type",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    return {
        value.strip().lower()
        for value in result.stdout.splitlines()
        if value.strip().lower() in {"audio", "video"}
    }


class LibraryIndexer:
    def __init__(self, database: Database, library_root: Path, ffprobe_binary: str = "ffprobe"):
        self.database = database
        self.library_root = library_root.resolve()
        self.ffprobe_binary = ffprobe_binary

    @staticmethod
    def _load_sidecar(path: Path) -> dict[str, Any]:
        try:
            with path.open("rb") as handle:
                contents = handle.read(MAX_SIDECAR_BYTES + 1)
            if len(contents) > MAX_SIDECAR_BYTES:
                return {}
            value = json.loads(contents.decode("utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return {}

    def _sidecar_for(self, media_path: Path) -> Path | None:
        exact = media_path.with_name(f"{media_path.stem}.info.json")
        if exact.is_file() and exact.resolve().is_relative_to(self.library_root):
            return exact
        media_id = _title_from_filename(media_path)[1]
        if media_id:
            matches = [
                path for path in media_path.parent.glob("*.info.json")
                if f"[{media_id}]" in path.name and path.is_file()
                and path.resolve().is_relative_to(self.library_root)
            ]
            if matches:
                return min(matches)
        return None

    def scan(self, progress: Callable[[float, str], None] | None = None) -> dict[str, int]:
        media_files = sorted(
            path for path in self.library_root.rglob("*")
            if path.suffix.lower() in MEDIA_EXTENSIONS and path.is_file()
            and path.resolve().is_relative_to(self.library_root)
        )
        return self._index_paths(media_files, progress)

    def index_file(self, path: Path, inspection: dict[str, Any]) -> None:
        """Publish an already probed import through the normal scanner path."""
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(self.library_root) or resolved.suffix.lower() not in MEDIA_EXTENSIONS:
            raise ValueError("Invalid media path")
        self._index_paths([resolved], None, {str(resolved): inspection})

    def _index_paths(
        self,
        media_files: list[Path],
        progress: Callable[[float, str], None] | None,
        inspected: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, int]:
        stats = {"files_seen": len(media_files), "indexed": 0, "with_metadata": 0, "legacy": 0}
        total = max(len(media_files), 1)
        batch: list[dict[str, Any]] = []
        cached: dict[str, tuple[str, str]] = {}

        for index, media_path in enumerate(media_files, start=1):
            if (index - 1) % 400 == 0:
                paths = media_files[index - 1:index - 1 + 400]
                cached = self.database.cached_inspections([str(p.resolve()) for p in paths])
            resolved = media_path.resolve()
            if not resolved.is_relative_to(self.library_root):
                continue
            try:
                stat = resolved.stat()
            except FileNotFoundError:
                continue  # Moved between enumeration and this batch.
            stamp = signature(stat)
            sidecar_path = self._sidecar_for(media_path)
            info = self._load_sidecar(sidecar_path) if sidecar_path else {}
            thumbnail_path = find_local_thumbnail(media_path, library_root=self.library_root)
            embedded = {}
            embedded_artist = False
            saved = cached.get(str(resolved))
            previous = json.loads(saved[1]) if saved else {}
            duration = _metadata_duration(info.get("duration"))
            # A complete downloader sidecar avoids another read over the NAS.
            # For local media gather all fields in the same pass as duration.
            if inspected or saved or duration is None or not thumbnail_path or not info.get("id"):
                if inspected and str(resolved) in inspected:
                    embedded = inspected[str(resolved)]
                elif saved and saved[0] == stamp:
                    embedded = previous
                else:
                    embedded = probe_local(resolved, self.ffprobe_binary)
                embedded_artist = bool(embedded.get("artist")) and not any(
                    _metadata_text(info.get(key)) for key in ("artist", "channel", "creator", "uploader")
                )
                for key, value in embedded.items():
                    if key not in info or (
                        key in ("title", "artist", "album", "album_artist")
                        and not _metadata_text(info[key])
                    ):
                        info[key] = value
                if duration is None:
                    duration = _metadata_duration(embedded.get("duration"))
                if embedded and previous:
                    # An edited file can remove a genre or chapter list. Never clear
                    # metadata merely because a probe failed or a sidecar is missing.
                    for key in ("tags", "chapters"):
                        if previous.get(key) and key not in info:
                            info[key] = []
            fallback_title, fallback_id = _title_from_filename(media_path)
            title = _metadata_text(info.get("title")) or fallback_title
            creator_name = (
                _metadata_text(info.get("channel"))
                or _metadata_text(info.get("uploader"))
                or _metadata_text(info.get("creator"))
                or _metadata_text(info.get("artist"))
                or _creator_from_path(media_path, self.library_root)
            )
            extractor = _canonical_extractor(info.get("extractor_key") or info.get("extractor"))
            media_id = _metadata_identifier(info.get("id")) or fallback_id
            creator_external_id = (
                _metadata_identifier(info.get("channel_id"))
                or _metadata_identifier(info.get("uploader_id"))
            )
            if not (media_id or creator_external_id or info.get("extractor") or info.get("extractor_key")):
                extractor = "local"
            fields = catalog_fields(info, path=media_path, root=self.library_root)
            batch.append(
                {
                    "extractor": extractor,
                    "identity_from_metadata": bool(
                        _metadata_text(info.get("extractor_key"))
                        or _metadata_text(info.get("extractor"))
                    ),
                    "media_id": media_id,
                    "source_url": _safe_remote_url(
                        info.get("webpage_url") or info.get("original_url")
                    ),
                    "title": title,
                    "creator_name": creator_name,
                    "creator_from_metadata": bool(
                        creator_external_id or any(
                            _metadata_text(info.get(key))
                            for key in ("channel", "uploader", "creator", "artist")
                        )
                    ),
                    "embedded_artist": embedded_artist,
                    "creator_directory": _creator_from_path(media_path, self.library_root),
                    "creator_external_id": creator_external_id,
                    "creator_thumbnail": _safe_remote_url(
                        info.get("channel_thumbnail")
                    ),
                    "upload_date": _metadata_text(info.get("upload_date")),
                    "duration_seconds": duration,
                    "description": _metadata_text(info.get("description")),
                    "thumbnail_url": _safe_remote_url(info.get("thumbnail")),
                    "thumbnail_path": str(thumbnail_path.resolve()) if thumbnail_path else None,
                    "file_path": str(resolved),
                    "file_size_bytes": stat.st_size,
                    "inspection": (stamp, embedded) if embedded else None,
                    "album_info": fields,
                    "episode_info": episode(fields),
                    "metadata_path": str(sidecar_path.resolve()) if sidecar_path else None,
                    "raw_metadata": {
                        **{
                            key: value for key, value in {
                                "id": media_id,
                                "extractor": _metadata_text(info.get("extractor")),
                                "channel_id": creator_external_id,
                            }.items() if value is not None
                        },
                        **fields,
                    },
                }
            )
            stats["indexed"] += 1
            stats["with_metadata" if sidecar_path else "legacy"] += 1
            if len(batch) >= 400:
                self.database.index_media_batch(batch)
                batch.clear()
            if progress and (index == len(media_files) or index % 250 == 0):
                progress(index / total, f"Indexed {index} of {len(media_files)} media files")
        if batch:
            self.database.index_media_batch(batch)
        return stats
