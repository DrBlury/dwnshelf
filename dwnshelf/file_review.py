"""Read-only, explicit checks of local files. Never change media or download state."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import stat
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from .background import run_thread_job
from .db import Database, utc_now

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    id: int
    original: str
    recorded_size: int | None
    path: Path
    info: os.stat_result

    def unchanged(self, current: os.stat_result) -> bool:
        first = self.info
        return (
            os.path.samestat(first, current)
            and current.st_size == first.st_size
            and current.st_mtime_ns == first.st_mtime_ns
            and current.st_ctime_ns == first.st_ctime_ns
        )


class Cancelled(Exception):
    pass


class FileReview:
    """One bounded reader per process. Publish a report only after the full pass."""

    def __init__(self, database: Database, library_dir: Path):
        self.db = database
        self.root = library_dir
        self._stop = Event()
        self._task: asyncio.Task | None = None
        self.status: dict[str, Any] = {"phase": "idle"}

    def begin(self) -> bool:
        if self._task:
            return False
        self._stop.clear()
        self.status = {"phase": "files", "done": 0, "total": 0}
        self._task = asyncio.create_task(self._run(), name="library-file-check")
        return True

    def cancel(self) -> None:
        if self._task:
            self._stop.set()

    async def close(self) -> None:
        if self._task:
            self.cancel()
            await self._task

    async def _run(self) -> None:
        try:
            await run_thread_job(self._check)
            self.status = {"phase": "idle"}
        except Cancelled:
            self.status = {"phase": "cancelled"}
        except Exception:
            logger.exception("Could not complete the library file check")
            self.status = {"phase": "failed"}
        finally:
            self._task = None

    def _checkpoint(self) -> None:
        if self._stop.is_set():
            raise Cancelled

    def _digest(self, item: Candidate, done: int, total: int) -> bytes | None:
        """Read a single candidate without following a swapped symlink or FIFO."""
        if item.path.resolve(strict=True) != item.path:
            return None
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(os.open(item.path, flags), "rb") as stream:
            if not item.unchanged(os.fstat(stream.fileno())):
                return None
            digest = hashlib.sha256()
            remaining = item.info.st_size
            while remaining:
                self._checkpoint()
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    return None
                digest.update(chunk)
                remaining -= len(chunk)
                done += len(chunk)
                self.status = {"phase": "compare", "done": done, "total": total}
            if not item.unchanged(os.fstat(stream.fileno())):
                return None
        return digest.digest()

    def _check(self) -> None:
        root = self.root.resolve()
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT id, file_path, file_size_bytes FROM videos
                WHERE status='available' ORDER BY id"""
            ).fetchall()

        sizes: dict[int, list[Candidate]] = defaultdict(list)
        seen = set()
        issues = []
        for i, row in enumerate(rows, 1):
            self._checkpoint()
            key, original, recorded = row
            self.status = {"phase": "files", "done": i, "total": len(rows)}
            try:
                if not original:
                    raise ValueError
                path = Path(original).resolve(strict=True)
                if not path.is_relative_to(root):
                    raise ValueError
                info = path.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError
            except (OSError, RuntimeError, ValueError):
                issues.append(("unavailable", None, 0, key, original, recorded))
                continue
            if not info.st_size:
                issues.append(("empty", None, 0, key, original, recorded))
                continue
            # A truncated download or an external edit can be unique in the library.
            # Prioritize the size change over any potential match until the next scan.
            if recorded is not None and info.st_size != recorded:
                issues.append(("changed", None, info.st_size, key, original, recorded))
                continue
            # Hard links to the same file are not separate physical copies.
            identity = (info.st_dev, info.st_ino) if info.st_ino else path
            if identity not in seen:
                seen.add(identity)
                sizes[info.st_size].append(
                    Candidate(key, original, recorded, path, info)
                )

        total = sum(
            size * len(group) for size, group in sizes.items() if len(group) > 1
        )
        done = compared = group_id = 0
        for size, candidates in sizes.items():
            if len(candidates) < 2:
                continue
            matches = defaultdict(list)
            for item in candidates:
                self._checkpoint()
                try:
                    digest = self._digest(item, done, total)
                except (OSError, ValueError, RuntimeError):
                    digest = None
                done += size
                if digest is None:
                    issues.append(
                        (
                            "changed",
                            None,
                            size,
                            item.id,
                            item.original,
                            item.recorded_size,
                        )
                    )
                else:
                    matches[digest].append(item)
                    compared += 1
            for group in matches.values():
                if len(group) < 2:
                    continue
                group_id += 1
                for item in group:
                    # Recheck the first file after reading the rest of the group.
                    try:
                        stable = item.unchanged(item.path.stat(follow_symlinks=False))
                    except OSError:
                        stable = False
                    issues.append(
                        (
                            "duplicate" if stable else "changed",
                            group_id if stable else None,
                            size,
                            item.id,
                            item.original,
                            item.recorded_size,
                        )
                    )

        self._checkpoint()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM file_issues")
            conn.executemany(
                """INSERT INTO file_issues(issue, match_id, bytes, video_id)
                   SELECT ?, ?, ?, id FROM videos WHERE id=? AND status='available'
                   AND file_path IS ? AND file_size_bytes IS ?""",
                issues,
            )
            conn.execute(
                "INSERT OR REPLACE INTO file_check(id, completed_at, checked, compared) VALUES (1, ?, ?, ?)",
                (utc_now(), len(rows), compared),
            )
            self._checkpoint()

    def report(self, matches: bool, offset: int, limit: int) -> dict[str, Any]:
        # A concurrent commit may publish a newer report during the read.
        # Keep polling if the check was still active at the start of this read.
        status = self.status
        if self._task and self._stop.is_set():
            status = {"phase": "stopping"}
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            row = conn.execute(
                "SELECT completed_at, checked, compared FROM file_check"
            ).fetchone()
            result: dict[str, Any] = {"last": dict(row) if row else None, "items": []}
            if row:
                # A member may have disappeared after the check. Never show a
                # singleton as a match, or count its size as a second copy.
                groups = """SELECT match_id, count(*) AS members, max(bytes) AS size
                    FROM file_issues WHERE match_id IS NOT NULL GROUP BY match_id HAVING count(*)>1"""
                result.update(
                    dict(
                        conn.execute(
                            f"""SELECT count(*) AS groups, COALESCE(sum(members),0) AS duplicates,
                    COALESCE(sum((members - 1) * size),0) AS extra_bytes FROM ({groups})"""
                        ).fetchone()
                    )
                )
                result["issues"] = conn.execute(
                    "SELECT count(*) FROM file_issues WHERE match_id IS NULL"
                ).fetchone()[0]
                if limit:
                    join = (
                        f"JOIN ({groups}) g ON g.match_id=f.match_id" if matches else ""
                    )
                    where = (
                        "f.match_id IS NOT NULL" if matches else "f.match_id IS NULL"
                    )
                    result["items"] = [
                        dict(item)
                        for item in conn.execute(
                            f"""SELECT v.id, COALESCE(v.display_title, v.title) AS title,
                               v.thumbnail_version, v.media_format, c.name AS creator_name,
                               f.match_id, f.bytes, f.issue
                            FROM file_issues f {join}
                            JOIN videos v ON v.id=f.video_id
                            LEFT JOIN creators c ON c.id=v.creator_id
                            WHERE {where}
                            ORDER BY f.bytes DESC, f.match_id, v.id LIMIT ? OFFSET ?""",
                            (limit, offset),
                        )
                    ]
        result.update(status)
        return result
