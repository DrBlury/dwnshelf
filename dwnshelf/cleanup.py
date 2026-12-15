"""Bind reviewed cleanup to individual files and preserve ambiguous sidecars."""

from __future__ import annotations

import os
import stat
from collections import defaultdict
from pathlib import Path
from typing import Any

from .formats import MEDIA_EXTENSIONS
from .library import THUMBNAIL_SUFFIXES
from .subtitles import TRACK_SUFFIX

FileIdentity = tuple[str, int, int, int, int, int]
SIDECARS = (*THUMBNAIL_SUFFIXES, ".info.json", ".description")


def _owners(name: str) -> set[str]:
    """All possible media stems for an exact, recognized sidecar name."""
    name = name.casefold()
    owners = {name[: -len(suffix)] for suffix in SIDECARS if name.endswith(suffix)}
    if name.endswith((".srt", ".vtt")):
        for index, char in enumerate(name):
            if char == "." and TRACK_SUFFIX.fullmatch(name[index:]):
                owners.add(name[:index])
    return owners


def _sidecars(directory: Path) -> dict[str, list[Path]]:
    media: dict[str, list[str]] = defaultdict(list)
    candidates: list[tuple[Path, set[str]]] = []
    for path in directory.iterdir():
        if path.suffix.casefold() in MEDIA_EXTENSIONS:
            media[path.stem.casefold()].append(path.name)
        elif path.name.casefold() in {
            "folder.jpg",
            "cover.jpg",
            "cover.png",
            "cover.webp",
        }:
            continue
        elif owners := _owners(path.name):
            candidates.append((path, owners))
    unique: dict[str, list[Path]] = defaultdict(list)
    for path, owners in candidates:
        names = [name for stem in owners for name in media.get(stem, ())]
        if len(names) == 1:
            unique[names[0]].append(path)
    return unique


def _identity(path: Path, info: os.stat_result) -> FileIdentity:
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("This file is no longer a regular media file")
    return (
        str(path),
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_dev,
        info.st_ino,
    )


def snapshot(
    videos: list[dict[str, Any]],
    library: Path,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Inspect each directory once per batch. Only the digest leaves the service."""
    root = library.resolve()
    folders: dict[Path, dict[str, list[Path]]] = {}
    result = []
    for video in videos:
        files: list[FileIdentity] = []
        result.append({**video, "_review_files": files})
        if not video.get("file_path") or video["status"] != "available":
            continue
        try:
            source = Path(video["file_path"])
            directory = source.parent.resolve()
            if (
                not directory.is_relative_to(root)
                or source.suffix.lower() not in MEDIA_EXTENSIONS
            ):
                raise ValueError(
                    "The media file is outside the configured library or unsupported"
                )
            path = directory / source.name
            try:
                info = path.lstat()
            except FileNotFoundError:
                # A missing original does not establish ownership of any sidecars.
                continue
            files.append(_identity(path, info))
            if directory not in folders:
                folders[directory] = _sidecars(directory)
            for candidate in folders[directory].get(path.name, ()):
                info = candidate.lstat()
                if stat.S_ISREG(info.st_mode):
                    files.append(_identity(candidate, info))
            files.sort()
        except (OSError, RuntimeError, ValueError):
            if strict:
                raise ValueError(
                    "Unable to verify the reviewed files. Review the selection again."
                ) from None
            files.clear()
    return result


def remove_reviewed(files: list[FileIdentity]) -> tuple[int, int]:
    """Never rediscover extra files between checking a review and executing it."""
    if not files:
        return 0, 0
    directory = Path(files[0][0]).parent
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Use the same open parent for verification and removal, even if renamed.
        for identity in files:
            path = Path(identity[0])
            current = os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
            if path.parent != directory or _identity(path, current) != identity:
                raise ValueError(
                    "A reviewed file changed. Review the remaining selection again."
                )
        for identity in files:
            os.unlink(Path(identity[0]).name, dir_fd=descriptor)
    finally:
        os.close(descriptor)
    return len(files), sum(item[1] for item in files)
