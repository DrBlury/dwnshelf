"""Local episode identification and shared, reversible library assignments."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any

# Require a delimited season and episode. A year or a track number by itself
# is never enough. Dwnshelf also creates "Season YYYY" folders for sources.
CODE = re.compile(
    r"(?:^|[ ._\[(\-])S(\d{1,4})[ ._-]*E(\d{1,5})(?=$|[ ._\])\-])",
    re.IGNORECASE | re.ASCII,
)
SEASON_FOLDER = re.compile(
    r"(?:season|s)[ ._-]*\d{1,4}|specials", re.IGNORECASE | re.ASCII
)


def _integer(value: object, minimum: int, maximum: int) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value.strip()):
        number = int(value.strip())
    else:
        return None
    return number if minimum <= number <= maximum else None


def _name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value[:400].replace("\0", " ").split())[:200]


def episode(
    info: dict[str, Any],
    *,
    path: Path | None = None,
    root: Path | None = None,
    title: str = "",
) -> dict[str, Any] | None:
    """Prefer explicit series tags, then a recognizable title or local filename."""
    name = _name(info.get("series")) or _name(info.get("show"))
    season = _integer(info.get("season_number"), 0, 9999)
    number = _integer(info.get("episode_number"), 1, 99999)
    if name and number and (season is not None or info.get("season_number") is None):
        return {
            "title": name,
            "season": season if season is not None else 1,
            "number": number,
        }

    for candidate in (
        _name(info.get("title")),
        _name(title),
        path.stem if path else "",
    ):
        match = CODE.search(candidate)
        if not match or not int(match[2]):
            continue
        label = candidate[: match.start()].strip(" ._-")
        if not label and path and root and path.is_relative_to(root):
            # Infer only a directory name inside the configured library.
            parent = path.parent
            if parent != root and SEASON_FOLDER.fullmatch(parent.name):
                parent = parent.parent
            if parent != root:
                label = parent.name
        inferred = name or _name(re.sub(r"[._]+", " ", label))
        if inferred:
            return {"title": inferred, "season": int(match[1]), "number": int(match[2])}
    return None


def _save(
    conn: sqlite3.Connection,
    video_id: int,
    value: dict | None,
    detected: str | None,
    edited: bool,
) -> None:
    if not edited and not value:
        conn.execute("DELETE FROM video_episodes WHERE video_id=?", (video_id,))
        return
    series_id = None
    if value:
        key = unicodedata.normalize("NFC", value["title"]).casefold()
        series_id = hashlib.sha256(key.encode()).hexdigest()[:24]
    data = value or {}
    conn.execute(
        """INSERT OR REPLACE INTO video_episodes
           (video_id, series_id, title, season, number, detected_json, edited)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            video_id,
            series_id,
            data.get("title"),
            data.get("season"),
            data.get("number"),
            detected,
            edited,
        ),
    )


def detect_episode(conn: sqlite3.Connection, video_id: int, value: dict | None) -> None:
    row = conn.execute(
        "SELECT edited, detected_json FROM video_episodes WHERE video_id=?", (video_id,)
    ).fetchone()
    detected = json.dumps(value, sort_keys=True) if value else None
    if detected == (row["detected_json"] if row else None):
        return
    if row and row["edited"]:
        conn.execute(
            "UPDATE video_episodes SET detected_json=? WHERE video_id=?",
            (detected, video_id),
        )
    else:
        _save(conn, video_id, value, detected, False)


def assign_episode(
    conn: sqlite3.Connection, video_id: int, value: dict | None, *, automatic: bool
) -> None:
    row = conn.execute(
        "SELECT detected_json FROM video_episodes WHERE video_id=?", (video_id,)
    ).fetchone()
    detected = row["detected_json"] if row else None
    if automatic:
        value = json.loads(detected) if detected else None
    _save(conn, video_id, value, detected, not automatic)
