"""Chunked imports into a shared library, independent of the download worker."""

from __future__ import annotations

import asyncio
import errno
import filecmp
import hashlib
import os
import re
import secrets
import stat
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi import Path as ApiPath

from .background import run_thread_job
from .formats import FORMAT_GROUPS
from .library import ID_AT_END, LibraryIndexer
from .media_tags import probe_local
from .music_lists import AUDIO_SQL

CHUNK_BYTES = 1024**2
MAX_BYTES = 512 * CHUNK_BYTES
MAX_AGE = 24 * 3600
TOKEN = r"^[0-9a-f]{48}$"
_PART = re.compile(r"[0-9a-f]{32}-[0-9a-f]{48}\.part")


def _filename(name: str) -> Path:
    if (
        not name or name.startswith(".") or name != name.strip()
        or len(name.encode()) > 220 or re.search(r"[/\\:\x00-\x1f\x7f]", name)
    ):
        raise HTTPException(422, "Choose a plain audio filename without folders")
    path = Path(name)
    if path.suffix.lower()[1:] not in FORMAT_GROUPS["audio"]:
        raise HTTPException(422, "Choose an AAC, FLAC, M4A, MP3, OGG, OPUS or WAV file")
    # Trailing [IDs] are reserved by the scanner for remote download identities.
    if match := ID_AT_END.search(path.stem):
        path = Path(f"{path.stem[:match.start()]}({match[1]}){path.suffix}")
    return path


def _directory(root: Path, name: str, *, create: bool) -> Path:
    path = root / name
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    elif not path.exists():
        raise HTTPException(404, "Upload not found")
    if path.is_symlink() or not path.is_dir():
        raise HTTPException(409, "Music import directory unavailable")
    return path


def _duplicate(indexer: LibraryIndexer, part: Path) -> int | None:
    # Narrow the candidates in SQLite before reading audio from network storage.
    with indexer.database.connect() as conn:
        rows = conn.execute(
            f"SELECT v.id, v.file_path FROM videos v WHERE v.file_size_bytes=? AND {AUDIO_SQL}",
            (part.stat().st_size,),
        ).fetchall()
    for row in rows:
        path = Path(row["file_path"])
        if not path.resolve().is_relative_to(indexer.library_root) or not path.is_file():
            continue
        try:
            if filecmp.cmp(part, path, shallow=False):
                return row["id"]
        except FileNotFoundError:
            continue
    return None


def _publish(indexer: LibraryIndexer, folder: Path, part: Path, name: Path) -> dict[str, Any]:
    inspection = probe_local(part, indexer.ffprobe_binary)
    if inspection.get("kind") != "audio":
        raise HTTPException(422, "No readable audio track found, or the file contains video")
    duplicate = _duplicate(indexer, part)
    if duplicate is not None:
        return {"id": duplicate, "duplicate": True}

    identity = part.stat()
    reserved = None
    with indexer.database.connect() as conn:
        for i in range(1, 1001):
            target = folder / (name.name if i == 1 else f"{name.stem} ({i}){name.suffix}")
            if target.with_suffix(".info.json").exists() or conn.execute(
                "SELECT 1 FROM videos WHERE file_path=?", (str(target),),
            ).fetchone():
                continue
            try:
                # The staging directory lives on the library volume. A hard
                # link publishes all bytes at once and never replaces a file.
                os.link(part, target)
                break
            except FileExistsError:
                continue
            except OSError as exc:
                if exc.errno not in {
                    errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.EACCES,
                    errno.ENOSYS, errno.EXDEV, errno.EMLINK, errno.EINVAL,
                }:
                    raise
                # Some SMB shares reject hard links. Reserve an entirely new
                # directory so rename never targets an existing library file.
                reserved = Path(tempfile.mkdtemp(prefix="Import-", dir=folder))
                target = reserved / name
                try:
                    part.rename(target)
                except OSError:
                    reserved.rmdir()
                    raise
                # Network filesystems can assign new file IDs on rename.
                identity = target.stat()
                break
        else:
            raise HTTPException(409, "Too many songs with that filename. Choose another name.")

    try:
        part.unlink(missing_ok=True)
        indexer.index_file(target, inspection)
        with indexer.database.connect() as conn:
            row = conn.execute(
                f"SELECT v.id FROM videos v WHERE v.file_path=? AND {AUDIO_SQL}", (str(target.resolve()),),
            ).fetchone()
        if not row:
            raise HTTPException(409, "Could not add this song. Check whether its artist is excluded.")
        return {"id": row[0], "duplicate": False}
    except Exception:
        if target.exists() and os.path.samestat(target.lstat(), identity):
            target.unlink()
            if reserved:
                reserved.rmdir()
        raise


def _accept(
    indexer: LibraryIndexer, viewer: str, token: str | None,
    name: Path | None = None, offset: int = 0, last: bool = False, data: bytes = b"",
) -> dict[str, Any]:
    if token is None and offset:
        raise HTTPException(409, "Start the upload at byte zero")
    # Keep both the staging and destination directories on the same share.
    first = token is None
    folder = _directory(indexer.library_root, "Music Imports", create=first)
    staging = _directory(folder, ".dwnshelf-uploads", create=first)
    owner = hashlib.sha256(viewer.encode()).hexdigest()[:32]
    suffix = hashlib.sha256(name.name.encode()).hexdigest()[:16] if name else ""
    if first:
        cutoff = time.time() - MAX_AGE
        for stale in staging.iterdir():
            if not _PART.fullmatch(stale.name):
                continue
            try:
                info = stale.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                stale.unlink(missing_ok=True)
        token = secrets.token_hex(16) + suffix
    part = staging / f"{owner}-{token}.part"
    if not first:
        if not part.is_file() or part.is_symlink():
            raise HTTPException(404, "Upload not found")
        if name is None:
            part.unlink()
            return {"cancelled": True}
        if time.time() - part.stat().st_mtime > MAX_AGE:
            part.unlink()
            raise HTTPException(404, "Upload expired. Start the file again.")
        if not token.endswith(suffix):
            raise HTTPException(409, "Use the same filename for all chunks")

    flags = os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    flags |= (os.O_CREAT | os.O_EXCL) if first else os.O_APPEND
    stream = os.fdopen(os.open(part, flags, 0o600), "wb")
    try:
        with stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != offset:
                raise HTTPException(409, "Upload offset changed. Start the file again.")
            stream.write(data)
    except OSError:
        # A partial write or failed flush cannot be acknowledged or resumed.
        # The client may not have received an upload ID yet.
        part.unlink(missing_ok=True)
        raise
    if not last:
        return {"upload": token, "offset": offset + len(data)}
    try:
        return _publish(indexer, folder, part, name)
    finally:
        part.unlink(missing_ok=True)


def install_music_import(app: FastAPI, viewer_key: Callable[[Request], str]) -> None:
    indexer = app.state.service.indexer
    lock = asyncio.Lock()

    async def accept(request: Request, token: str | None, *args) -> dict[str, Any]:
        # Serialize offset checks, cancellation and duplicate detection. Probing
        # and file I/O run off the event loop, even with the worker disabled.
        async with lock:
            try:
                return await run_thread_job(_accept, indexer, viewer_key(request), token, *args)
            except OSError as exc:
                raise HTTPException(507, "Could not write to the library. Check storage and permissions.") from exc

    @app.post("/api/music/import")
    async def import_song(
        request: Request,
        filename: str,
        offset: Annotated[int, Query(ge=0)] = 0,
        last: bool = False,
        upload: Annotated[str | None, Query(pattern=TOKEN)] = None,
    ) -> dict[str, Any]:
        name = _filename(filename)
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/octet-stream":
            raise HTTPException(415, "Send the file as application/octet-stream")
        data = await request.body()
        if not data:
            raise HTTPException(422, "The file chunk is empty")
        end = offset + len(data)
        if len(data) > CHUNK_BYTES or end > MAX_BYTES or (end == MAX_BYTES and not last):
            raise HTTPException(413, "Use chunks up to 1 MiB and files up to 512 MiB")
        return await accept(request, upload, name, offset, last, data)

    @app.delete("/api/music/import/{upload}")
    async def cancel_import(
        request: Request, upload: Annotated[str, ApiPath(pattern=TOKEN)],
    ) -> dict[str, Any]:
        return await accept(request, upload)
