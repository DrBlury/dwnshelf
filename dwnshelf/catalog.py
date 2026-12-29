"""Catalog curation and viewer-owned data, independent of the downloader."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from .db import PLAYBACK_COLUMNS, VIEWER_JOINS, Database
from .episodes import assign_episode
from .library import chapter_list


def _now() -> str:
    return datetime.now(UTC).isoformat()


def fit_mix(items: list[dict[str, Any]], seconds: int) -> list[dict[str, Any]]:
    """Keep the fullest combination of whole titles from a shuffled sample.

    Bit n records whether n seconds can be filled. Keeping the previous sets
    lets us recover the titles, preferring earlier picks when there is a tie.
    Round each duration up so fractional seconds never overrun the budget.
    """
    reachable = 1  # An empty queue takes zero seconds.
    mask = (1 << (seconds + 1)) - 1
    steps = []
    for item in items:
        length = math.ceil(item["duration_seconds"])
        steps.append((reachable, length, item))
        reachable |= (reachable << length) & mask
        if reachable.bit_length() == seconds + 1:
            break
    remaining = reachable.bit_length() - 1
    chosen = []
    for previous, length, item in reversed(steps):
        if not (previous >> remaining) & 1:
            chosen.append(item)
            remaining -= length
    return chosen[::-1]


class Catalog:
    def __init__(self, database: Database):
        self.db = database

    def home_layout(self, viewer: str) -> dict[str, Any]:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT layout_json FROM viewer_layouts WHERE viewer=?", (viewer,)
            ).fetchone()
        return json.loads(row["layout_json"]) if row else {}

    def set_home_layout(self, viewer: str, layout: dict[str, Any]) -> None:
        with self.db.connect() as connection:
            connection.execute(
                """INSERT INTO viewer_layouts(viewer,layout_json) VALUES (?,?)
                ON CONFLICT(viewer) DO UPDATE SET layout_json=excluded.layout_json""",
                (viewer, json.dumps(layout)),
            )

    @contextmanager
    def _editing(self, ids: list[int]) -> Iterator[sqlite3.Connection]:
        """Validate the entire selection under the same lock as its write."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            count = conn.execute(
                f"SELECT count(*) FROM videos WHERE id IN ({','.join('?' for _ in ids)}) "
                "AND status='available'",
                ids,
            ).fetchone()[0]
            if count != len(set(ids)):
                raise LookupError("One or more videos are no longer available")
            yield conn

    def watch_later(self, viewer: str, ids: list[int], save: bool) -> None:
        with self._editing(ids) as conn:
            if save:
                # A bulk add keeps selection order. A retry leaves existing dates alone.
                conn.executemany(
                    "INSERT OR IGNORE INTO watch_later(viewer, video_id, saved_at) VALUES (?,?,?)",
                    [(viewer, video_id, _now()) for video_id in reversed(ids)],
                )
            else:
                conn.executemany(
                    "DELETE FROM watch_later WHERE viewer=? AND video_id=?",
                    [(viewer, video_id) for video_id in ids],
                )

    def apply_selection(self, viewer: str, ids: list[int], action: str) -> None:
        """All titles must still be available, including ones no longer on the page."""
        ids = list(dict.fromkeys(ids))
        with self._editing(ids) as conn:
            if action in ("favorite", "unfavorite"):
                save = action == "favorite"
                now = _now()
                conn.executemany(
                    """UPDATE videos SET favorite=?,
                       favorited_at=CASE WHEN ? THEN COALESCE(favorited_at, ?) ELSE NULL END,
                       updated_at=? WHERE id=?""",
                    [(save, save, now, now, key) for key in ids],
                )
            elif action == "watched":
                conn.executemany(
                    """INSERT INTO playback(viewer, video_id, watched, position_seconds, last_played_at)
                       VALUES (?,?,1,0,?)
                       ON CONFLICT(viewer,video_id) DO UPDATE SET
                         watched=1, position_seconds=0, last_played_at=excluded.last_played_at
                       WHERE playback.watched=0""",
                    [(viewer, key, _now()) for key in reversed(ids)],
                )
            elif action == "unplayed":
                conn.executemany(
                    "DELETE FROM playback WHERE viewer=? AND video_id=?",
                    [(viewer, key) for key in ids],
                )
            else:
                raise ValueError("Invalid selection action")

    def save_bookmark(
        self, viewer: str, video_id: int, position_ms: int, label: str
    ) -> int:
        with self._editing([video_id]) as conn:
            return conn.execute(
                """INSERT INTO bookmarks(viewer, video_id, position_ms, label, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(viewer, video_id, position_ms) DO UPDATE SET
                   label=excluded.label, updated_at=excluded.updated_at RETURNING id""",
                (viewer, video_id, position_ms, label, _now()),
            ).fetchone()[0]

    def delete_bookmark(self, viewer: str, bookmark_id: int) -> bool:
        with self.db.connect() as conn:
            return bool(
                conn.execute(
                    "DELETE FROM bookmarks WHERE viewer=? AND id=?",
                    (viewer, bookmark_id),
                ).rowcount
            )

    def bookmarks(
        self, viewer: str, query: str, limit: int, offset: int
    ) -> dict[str, Any]:
        where = "WHERE b.viewer=? AND v.status='available'"
        values = [viewer]
        if query.strip():
            where += """ AND (instr(lower(b.label), lower(?)) OR instr(lower(v.title), lower(?))
                          OR instr(lower(v.display_title), lower(?)))"""
            values.extend([query.strip()] * 3)
        source = "FROM bookmarks b JOIN videos v ON v.id=b.video_id"
        with self.db.connect() as conn:
            total = conn.execute(
                f"SELECT count(*) {source} {where}", values
            ).fetchone()[0]
            rows = conn.execute(
                f"""SELECT b.id, b.video_id, b.position_ms, b.label, b.updated_at,
                    COALESCE(v.display_title, v.title) AS title, v.thumbnail_version,
                    c.name AS creator_name
                    {source} LEFT JOIN creators c ON c.id=v.creator_id {where}
                    ORDER BY b.updated_at DESC, b.id DESC LIMIT ? OFFSET ?""",
                [*values, limit, offset],
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total}

    def edit_notes(
        self,
        ids: list[int],
        *,
        tags: list[str],
        action: str,
        synopsis: str | None = None,
    ) -> None:
        with self._editing(ids) as conn:
            if synopsis is not None:
                conn.execute(
                    """INSERT INTO video_notes(video_id, synopsis) VALUES (?, ?)
                       ON CONFLICT(video_id) DO UPDATE SET synopsis=excluded.synopsis""",
                    (ids[0], synopsis),
                )
            if action == "replace":
                conn.execute("DELETE FROM video_labels WHERE video_id=?", (ids[0],))
            command = (
                "DELETE FROM video_labels WHERE video_id=? AND name=?"
                if action == "remove"
                else "INSERT OR IGNORE INTO video_labels(video_id, name) VALUES (?, ?)"
            )
            conn.executemany(
                command, [(video_id, tag) for video_id in ids for tag in tags]
            )
            if action == "add":
                for video_id in set(ids):
                    if (
                        conn.execute(
                            "SELECT COUNT(*) FROM video_labels WHERE video_id=?",
                            (video_id,),
                        ).fetchone()[0]
                        > 50
                    ):
                        raise ValueError("Each video can have up to 50 library tags")

    def albums(
        self, query: str = "", *, album_id: str | None = None, limit: int = 24, offset: int = 0,
    ) -> dict[str, Any]:
        where = ["v.status='available'"]
        params = []
        if album_id:
            where.append("a.album_id=?")
            params.append(album_id)
        if query.strip():
            where.append("(instr(lower(a.artist),lower(?)) OR instr(lower(a.title),lower(?)))")
            params.extend([query.strip(), query.strip()])
        source = f"""FROM album_tracks a JOIN videos v ON v.id=a.video_id
                     WHERE {' AND '.join(where)}"""
        # Select the page before looking up artwork. Ranking every track in
        # the library for each request made a large album grid slow on a NAS.
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""WITH releases AS (
                        SELECT a.album_id AS id, min(a.title) AS title, min(a.artist) AS artist,
                               min(a.year) AS year, count(*) AS tracks, count(DISTINCT a.disc) AS discs,
                               sum(v.duration_seconds) AS duration_seconds, count(*) OVER () AS total
                        {source}
                        GROUP BY a.album_id
                        ORDER BY artist COLLATE NOCASE, year DESC, title COLLATE NOCASE, id
                        LIMIT ? OFFSET ?
                    )
                    SELECT r.*, cover.id AS cover_id, cover.thumbnail_version
                    FROM releases r JOIN videos cover ON cover.id=(
                        SELECT t.video_id FROM album_tracks t JOIN videos v ON v.id=t.video_id
                        WHERE t.album_id=r.id AND v.status='available'
                        ORDER BY (v.thumbnail_path IS NOT NULL OR EXISTS (
                            SELECT 1 FROM media_inspections i
                            WHERE i.video_id=v.id AND i.art_index IS NOT NULL
                        ) OR EXISTS (
                            SELECT 1 FROM video_posters WHERE video_id=v.id
                        )) DESC, t.disc, t.track IS NULL, t.track, v.id LIMIT 1
                    )
                    ORDER BY r.artist COLLATE NOCASE, r.year DESC, r.title COLLATE NOCASE, r.id""",
                (*params, limit, offset),
            ).fetchall()
            total = rows[0]["total"] if rows else 0
            if not rows and offset:
                # The UI needs the last valid page for an outdated deep link.
                total = conn.execute(
                    f"SELECT count(DISTINCT a.album_id) {source}", params
                ).fetchone()[0]
        items = [dict(row) for row in rows]
        for item in items:
            del item["total"]
        return {"total": total, "items": items}

    def album_tracks(
        self, viewer: str, album_id: str, query: str, *, limit: int, offset: int,
    ) -> dict[str, Any]:
        albums = self.albums(album_id=album_id)["items"]
        if not albums:
            return {"album": None, "items": [], "total": 0}
        where = ["a.album_id=?", "v.status='available'"]
        params = [album_id]
        if query.strip():
            where.append(
                "(instr(lower(v.title),lower(?)) OR instr(lower(v.display_title),lower(?)) "
                "OR instr(lower(c.name),lower(?)))"
            )
            params.extend([query.strip()] * 3)
        source = """FROM album_tracks a JOIN videos v ON v.id=a.video_id
                    LEFT JOIN creators c ON c.id=v.creator_id"""
        predicate = " AND ".join(where)
        with self.db.connect() as conn:
            total = conn.execute(
                f"SELECT count(*) {source} WHERE {predicate}", params,
            ).fetchone()[0]
            rows = conn.execute(
                f"""SELECT v.id, v.title, v.display_title, v.source_url, v.thumbnail_version,
                          v.creator_id, c.name AS creator_name, v.duration_seconds, v.status,
                          v.upload_date, v.favorite, v.media_format, v.file_size_bytes,
                          a.disc, a.track, {PLAYBACK_COLUMNS}
                    {source} {VIEWER_JOINS} WHERE {predicate}
                    ORDER BY a.disc, a.track IS NULL, a.track,
                             COALESCE(v.display_title,v.title) COLLATE NOCASE, v.id
                    LIMIT ? OFFSET ?""",
                (viewer, viewer, *params, limit, offset),
            ).fetchall()
        return {"album": albums[0], "total": total, "items": [dict(row) for row in rows]}

    def set_episode(self, video_id: int, value: dict | None, *, automatic: bool) -> None:
        with self._editing([video_id]) as conn:
            assign_episode(conn, video_id, value, automatic=automatic)

    def details(self, viewer: str, video: dict[str, Any]) -> dict[str, Any]:
        video_id = video["id"]
        try:
            raw = json.loads(video["raw_metadata_json"])
        except (ValueError, RecursionError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        tags = raw.get("tags")
        source_tags = (
            list(
                dict.fromkeys(
                    tag.strip()
                    for tag in tags
                    if isinstance(tag, str) and 0 < len(tag.strip()) <= 100
                )
            )[:100]
            if isinstance(tags, list)
            else []
        )
        with self.db.connect() as conn:
            assignment = conn.execute(
                """SELECT series_id AS id, title, season, number, edited, detected_json
                   FROM video_episodes WHERE video_id=?""", (video_id,),
            ).fetchone()
            album = conn.execute(
                "SELECT album_id AS id, title, artist, disc, track FROM album_tracks WHERE video_id=?",
                (video_id,),
            ).fetchone()
            synopsis = conn.execute(
                "SELECT synopsis FROM video_notes WHERE video_id=?", (video_id,)
            ).fetchone()
            tags = conn.execute(
                "SELECT name FROM video_labels WHERE video_id=? ORDER BY name",
                (video_id,),
            ).fetchall()
            groups = conn.execute(
                """SELECT c.id, c.name FROM collection_videos cv
                   JOIN collections c ON c.id=cv.collection_id
                   WHERE cv.video_id=? ORDER BY c.name LIMIT 100""",
                (video_id,),
            ).fetchall()
            bookmarks = conn.execute(
                """SELECT id, label, position_ms FROM bookmarks
                   WHERE viewer=? AND video_id=? ORDER BY position_ms LIMIT 500""",
                (viewer, video_id),
            ).fetchall()
            # Narrow candidates using indexed relationships. Do not parse every
            # extractor payload or expose raw paths for a recommendation.
            related = conn.execute(
                f"""WITH by_creator AS (
                       SELECT id FROM videos WHERE creator_id=? AND status='available'
                       ORDER BY id DESC LIMIT 200
                   ), by_collection AS (
                       SELECT other.video_id FROM collection_videos mine
                       JOIN collection_videos other ON mine.collection_id=other.collection_id
                       WHERE mine.video_id=? LIMIT 200
                   ), by_label AS (
                       SELECT other.video_id FROM video_labels mine
                       JOIN video_labels other ON mine.name=other.name
                       WHERE mine.video_id=? LIMIT 200
                   ), by_tag AS (
                       SELECT other.video_id FROM imported_video_tags mine
                       JOIN imported_video_tags other ON mine.name=other.name
                       WHERE mine.video_id=? AND other.status='available' LIMIT 200
                   ), candidates(id, priority) AS (
                       SELECT id, 1 FROM by_creator UNION ALL
                       SELECT video_id, 2 FROM by_collection UNION ALL
                       SELECT video_id, 3 FROM by_label UNION ALL
                       SELECT video_id, 4 FROM by_tag
                   ), ranked AS (SELECT id, min(priority) AS priority FROM candidates GROUP BY id)
                   SELECT v.id, v.title, v.display_title, v.source_url, v.thumbnail_version,
                          v.creator_id, c.name AS creator_name, v.duration_seconds, v.status,
                          v.upload_date, v.favorite, v.media_format, v.file_size_bytes, {PLAYBACK_COLUMNS}
                   FROM ranked r JOIN videos v ON v.id=r.id
                   LEFT JOIN creators c ON c.id=v.creator_id {VIEWER_JOINS}
                   WHERE v.id!=? AND v.status='available'
                   ORDER BY COALESCE(p.watched,0), r.priority, v.id DESC LIMIT 8""",
                (
                    video.get("creator_id"),
                    video_id,
                    video_id,
                    video_id,
                    viewer,
                    viewer,
                    video_id,
                ),
            ).fetchall()
        return {
            "episode": {
                key: assignment[key] for key in ("id", "title", "season", "number")
            } if assignment and assignment["id"] else None,
            "episode_edited": bool(assignment and assignment["edited"]),
            "episode_detected": json.loads(assignment["detected_json"])
                if assignment and assignment["detected_json"] else None,
            "album": dict(album) if album else None,
            "synopsis": synopsis[0] if synopsis else "",
            "tags": [row[0] for row in tags],
            "source_tags": source_tags,
            "chapters": chapter_list(
                raw.get("chapters"), video.get("duration_seconds")
            ),
            "collections": [dict(row) for row in groups],
            "bookmarks": [dict(row) for row in bookmarks],
            "related": [dict(row) for row in related],
        }

    def search(self, viewer: str, query: str) -> dict[str, list[dict[str, Any]]]:
        """Find destinations by literal name. Private results require the current viewer."""
        with self.db.connect() as conn:

            def matches(sql: str, *args: str) -> list[dict[str, Any]]:
                return [dict(row) for row in conn.execute(sql, args)]

            return {
                "creators": matches(
                    """SELECT c.id, c.name FROM creators c
                       WHERE c.excluded=0 AND instr(lower(c.name), lower(?)) AND EXISTS
                         (SELECT 1 FROM videos v WHERE v.creator_id=c.id AND v.status='available')
                       ORDER BY c.name COLLATE NOCASE LIMIT 4""",
                    query,
                ),
                "series": matches(
                    """SELECT e.series_id AS id, min(e.title) AS title, count(*) AS episodes
                       FROM video_episodes e CROSS JOIN videos v ON v.id=e.video_id
                       WHERE v.status='available' AND instr(lower(e.title), lower(?))
                       GROUP BY e.series_id ORDER BY title COLLATE NOCASE LIMIT 4""",
                    query,
                ),
                "albums": matches(
                    """SELECT a.album_id AS id, min(a.title) AS title, min(a.artist) AS artist
                       FROM album_tracks a JOIN videos v ON v.id=a.video_id
                       WHERE v.status='available' AND (instr(lower(a.title), lower(?))
                          OR instr(lower(a.artist), lower(?)))
                       GROUP BY a.album_id ORDER BY title COLLATE NOCASE LIMIT 4""",
                    query, query,
                ),
                "collections": matches(
                    """SELECT id, name FROM collections WHERE instr(lower(name), lower(?))
                       ORDER BY name LIMIT 4""",
                    query,
                ),
                "tags": matches(
                    """SELECT name FROM imported_video_tags
                       WHERE status='available' AND instr(lower(name), lower(?))
                       UNION SELECT l.name FROM video_labels l JOIN videos v ON v.id=l.video_id
                       WHERE v.status='available' AND instr(lower(l.name), lower(?))
                       ORDER BY name LIMIT 5""",
                    query,
                    query,
                ),
                "bookmarks": matches(
                    """SELECT b.label, b.video_id, b.position_ms,
                              COALESCE(v.display_title, v.title) AS title
                       FROM bookmarks b JOIN videos v ON v.id=b.video_id
                       WHERE b.viewer=? AND v.status='available' AND instr(lower(b.label), lower(?))
                       ORDER BY b.updated_at DESC, b.id DESC LIMIT 4""",
                    viewer,
                    query,
                ),
                "shelves": [
                    shelf
                    for shelf in self.saved_views(viewer)
                    if query.casefold() in shelf["name"].casefold()
                ][:4],
            }

    def saved_views(self, viewer: str) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT id, name, filters_json, pinned FROM saved_views
                   WHERE viewer=? ORDER BY pinned DESC, updated_at DESC, id DESC""",
                (viewer,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "pinned": bool(row["pinned"]),
                "filters": json.loads(row["filters_json"]),
            }
            for row in rows
        ]

    def save_view(
        self,
        viewer: str,
        name: str,
        filters: dict[str, Any],
        pinned: bool,
        view_id: int | None,
    ) -> int:
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            count, pins = conn.execute(
                """SELECT count(*), coalesce(sum(pinned),0) FROM saved_views
                   WHERE viewer=? AND id IS NOT ?""",
                (viewer, view_id),
            ).fetchone()
            if count >= 100:
                raise ValueError("You can save up to 100 smart shelves")
            if pinned and pins >= 5:
                raise ValueError(
                    "Unpin a shelf first. You can show five smart shelves on Overview."
                )
            values = (name, json.dumps(filters), int(pinned), _now(), viewer)
            try:
                if view_id is None:
                    return conn.execute(
                        """INSERT INTO saved_views(name, filters_json, pinned, updated_at, viewer)
                           VALUES (?, ?, ?, ?, ?)""",
                        values,
                    ).lastrowid
                if not conn.execute(
                    """UPDATE saved_views SET name=?, filters_json=?, pinned=?, updated_at=?
                       WHERE viewer=? AND id=?""",
                    (*values, view_id),
                ).rowcount:
                    raise LookupError("Shelf not found")
                return view_id
            except sqlite3.IntegrityError as exc:
                raise ValueError("You already have a shelf with that name") from exc

    def delete_view(self, viewer: str, view_id: int) -> bool:
        with self.db.connect() as conn:
            return bool(
                conn.execute(
                    "DELETE FROM saved_views WHERE viewer=? AND id=?", (viewer, view_id)
                ).rowcount
            )
