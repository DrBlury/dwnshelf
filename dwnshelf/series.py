"""Series and seasons with viewer-specific progress and episode order."""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import PLAYBACK_COLUMNS, VIEWER_JOINS, Database

# Extras (season zero) follow the regular seasons. Ties are deterministic even
# when the library holds more than one cut of an episode.
ORDER = "e.season=0, e.season, e.number, e.video_id"
# Keep SQLite on the episode index first. Without this join order a cover
# lookup can walk every available video once per series on the current page.
SOURCE = "FROM video_episodes e CROSS JOIN videos v ON v.id=e.video_id"
PLAYED = "LEFT JOIN playback p ON p.viewer=? AND p.video_id=v.id"


def _shows(
    conn: sqlite3.Connection,
    viewer: str,
    series_id: str | None,
    query: str,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    params = [viewer]
    where = "e.series_id IS NOT NULL AND v.status='available'"
    if series_id:
        where += " AND e.series_id=?"
        params.append(series_id)
    elif query:
        where += " AND instr(lower(e.title), lower(?))"
        params.append(query)
    source = f"{SOURCE} {PLAYED} WHERE {where}"
    rows = conn.execute(
        f"""WITH shows AS (
               SELECT e.series_id AS id, min(e.title) AS title, count(*) AS episodes,
                      count(DISTINCT e.season) AS seasons, sum(COALESCE(p.watched,0)) AS watched,
                      max(p.last_played_at) AS last_played_at, sum(v.duration_seconds) AS duration_seconds,
                      count(*) OVER () AS total
               {source}
               GROUP BY e.series_id
               ORDER BY title COLLATE NOCASE, id LIMIT ? OFFSET ?
           )
           SELECT shows.*, cover.id AS cover_id, cover.thumbnail_version
           FROM shows JOIN videos cover ON cover.id=(
               SELECT e.video_id {SOURCE}
               WHERE e.series_id=shows.id AND v.status='available'
               ORDER BY {ORDER} LIMIT 1
           )
           ORDER BY shows.title COLLATE NOCASE, shows.id""",
        (*params, limit, offset),
    ).fetchall()
    total = rows[0]["total"] if rows else 0
    if not rows and offset:
        total = conn.execute(
            f"SELECT count(DISTINCT e.series_id) {source}", params
        ).fetchone()[0]
    items = [dict(row) for row in rows]
    for item in items:
        del item["total"]
    return {"total": total, "items": items}


def series_page(
    db: Database,
    viewer: str,
    series_id: str | None,
    season: int | None,
    query: str,
    *,
    limit: int,
    offset: int,
    start: int | None = None,
) -> dict[str, Any]:
    query = query.strip()
    with db.connect() as conn:
        conn.execute("BEGIN")
        if not series_id:
            return _shows(conn, viewer, None, query, limit, offset)
        shows = _shows(conn, viewer, series_id, "", 1, 0)
        result: dict[str, Any] = {
            "series": None,
            "seasons": [],
            "next": None,
            "total": 0,
            "items": [],
        }
        if not shows["items"]:
            return result
        result["series"] = shows["items"][0]
        where = "e.series_id=? AND v.status='available'"
        params: list[Any] = [series_id]
        result["seasons"] = [
            dict(row)
            for row in conn.execute(
                f"""SELECT e.season, count(*) AS episodes, sum(COALESCE(p.watched,0)) AS watched
                {SOURCE} {PLAYED} WHERE {where}
                GROUP BY e.season ORDER BY e.season=0, e.season""",
                (viewer, series_id),
            )
        ]
        if season is not None:
            where += " AND e.season=?"
            params.append(season)
        # Keep the recommendation independent of the episode title search.
        next_up = conn.execute(
            f"""SELECT v.id, COALESCE(v.display_title,v.title) AS title,
                       v.thumbnail_version, e.season, e.number,
                       p.position_seconds, COALESCE(p.watched,0) AS watched,
                       row_number() OVER (ORDER BY {ORDER})-1 AS position
                {SOURCE} {PLAYED} WHERE {where}
                ORDER BY CASE WHEN p.watched=1 THEN 2 WHEN p.position_seconds>0 THEN 0 ELSE 1 END,
                         CASE WHEN p.position_seconds>0 THEN p.last_played_at END DESC,
                         {ORDER} LIMIT 1""",
            (viewer, *params),
        ).fetchone()
        result["next"] = dict(next_up) if next_up else None
        if start is not None:
            where += """ AND (e.season=0, e.season, e.number, e.video_id) >= (
                SELECT s.season=0, s.season, s.number, s.video_id
                FROM video_episodes s JOIN videos sv ON sv.id=s.video_id
                WHERE s.video_id=? AND s.series_id=e.series_id AND sv.status='available')"""
            params.append(start)
        if query:
            where += """ AND (instr(lower(v.title),lower(?)) OR instr(lower(v.display_title),lower(?))
                        OR instr(lower(printf('S%02dE%02d',e.season,e.number)),lower(?)))"""
            params.extend([query] * 3)
        result["total"] = conn.execute(
            f"SELECT count(*) {SOURCE} WHERE {where}", params
        ).fetchone()[0]
        result["items"] = [
            dict(row)
            for row in conn.execute(
                f"""SELECT v.id, v.title, v.display_title, v.source_url, v.thumbnail_version,
                       v.creator_id, c.name AS creator_name, v.duration_seconds, v.status,
                       v.upload_date, v.favorite, v.media_format, v.file_size_bytes,
                       e.season, e.number, {PLAYBACK_COLUMNS}
                {SOURCE} LEFT JOIN creators c ON c.id=v.creator_id
                {VIEWER_JOINS} WHERE {where}
                ORDER BY {ORDER} LIMIT ? OFFSET ?""",
                (viewer, viewer, *params, limit, offset),
            )
        ]
        return result


def next_episodes(db: Database, viewer: str) -> list[dict[str, Any]]:
    """One regular episode per started series with no unfinished playback.

    An in-progress title already appears in Continue watching. Use the viewer
    index to avoid walking every episode on every Overview refresh.
    """
    with db.connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                """WITH started AS (
                   SELECT e.series_id, max(p.last_played_at) AS recent
                   FROM playback p JOIN video_episodes e ON e.video_id=p.video_id
                   JOIN videos v ON v.id=p.video_id
                   WHERE p.viewer=? AND e.series_id IS NOT NULL AND v.status='available'
                   GROUP BY e.series_id
                   HAVING min(p.watched)=1
               )
               SELECT v.id, COALESCE(v.display_title,v.title) AS title, v.thumbnail_version,
                      e.series_id, e.title AS series_title, e.season, e.number
               FROM started s JOIN video_episodes e ON e.video_id=(
                   SELECT t.video_id FROM video_episodes t JOIN videos available ON available.id=t.video_id
                   WHERE t.series_id=s.series_id AND available.status='available' AND t.season>0
                     AND NOT EXISTS (SELECT 1 FROM playback seen WHERE seen.viewer=? AND seen.video_id=t.video_id)
                   ORDER BY t.season, t.number, t.video_id LIMIT 1
               )
               JOIN videos v ON v.id=e.video_id
               ORDER BY s.recent DESC, s.series_id LIMIT 12""",
                (viewer, viewer),
            )
        ]
