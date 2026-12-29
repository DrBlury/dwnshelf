"""Browse available local songs and correct their catalog tags."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .catalog_api import MAX_DATABASE_INTEGER, CatalogId
from .db import PLAYBACK_COLUMNS, VIEWER_JOINS, utc_now
from .media_tags import album_identifier
from .music_lists import AUDIO_SQL, TrackId

View = Literal["all", "liked", "recent", "playlist", "album", "artist"]
Sort = Literal["default", "title", "artist", "album", "newest", "duration"]
Search = Annotated[str, Query(max_length=200, pattern=r"^[^\x00]*$")]
PageSize = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=MAX_DATABASE_INTEGER)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00-\x1f]*$")]
Number = Annotated[int, Field(strict=True, ge=1, le=99999)]


class TrackQuery(BaseModel):
    view: View = "all"
    playlist: CatalogId | None = None
    album: str | None = Field(None, pattern=r"^[a-f0-9]{24}$")
    artist: Search = ""
    q: Search = ""
    sort: Sort = "default"


class TrackPage(TrackQuery):
    limit: PageSize = 50
    offset: Offset = 0


class SongIds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_ids: list[TrackId] = Field(max_length=500)


class SongEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]+$",
    )]
    artist: Annotated[Tag, Field(min_length=1)]
    album_title: Tag | None = None
    album_artist: Tag | None = None
    year: Annotated[int, Field(strict=True, ge=1000, le=2999)] | None = None
    disc: Number | None = None
    track: Number | None = None


# A compilation's album artist may differ from the actual performer. Local tracks
# without album tags still have a creator from the scanner. Never project raw tags.
_AUDIO = f"""
    SELECT v.id, v.title, v.display_title, v.duration_seconds,
           coalesce(v.downloaded_at, v.discovered_at) AS added,
           coalesce(e.artist,
              CASE WHEN json_valid(v.raw_metadata_json) THEN
                CASE WHEN json_type(v.raw_metadata_json, '$.artist')='text' THEN
                  nullif(trim(substr(json_extract(v.raw_metadata_json, '$.artist'), 1, 200)), '')
                END
              END,
              nullif(trim(substr(c.name, 1, 200)), ''), a.artist, 'Unknown artist'
           ) AS artist,
           CASE WHEN e.video_id IS NULL THEN a.artist ELSE e.album_artist END AS album_artist,
           CASE WHEN e.video_id IS NULL THEN a.title ELSE e.album_title END AS album_title,
           CASE WHEN e.video_id IS NULL THEN a.album_id ELSE e.album_id END AS album_id,
           CASE WHEN e.video_id IS NULL THEN a.year ELSE e.year END AS year,
           CASE WHEN e.video_id IS NULL THEN a.disc ELSE e.disc END AS disc,
           CASE WHEN e.video_id IS NULL THEN a.track ELSE e.track END AS track,
           (e.video_id IS NOT NULL OR v.display_title IS NOT NULL) AS edited,
           v.thumbnail_path IS NOT NULL AS has_cover
    FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
    LEFT JOIN album_tracks a ON a.video_id=v.id
    LEFT JOIN music_overrides e ON e.video_id=v.id
    WHERE {AUDIO_SQL}
"""
_SEARCH = """(instr(fold(t.title), :q) OR instr(fold(t.display_title), :q)
              OR instr(fold(t.artist), :q) OR instr(fold(t.album_artist), :q)
              OR instr(fold(t.album_title), :q))"""
_DISC = "t.disc, t.track IS NULL, t.track, fold(coalesce(t.display_title, t.title)), t.id"
_ORDER = {
    "artist": f"fold(t.artist), fold(t.album_title), t.album_id, {_DISC}",
    "album": f"t.album_id IS NULL, fold(t.album_title), fold(t.album_artist), t.album_id, {_DISC}",
    "title": "fold(coalesce(t.display_title, t.title)), t.id",
    "newest": "t.added DESC, t.id DESC",
    "duration": "t.duration_seconds DESC, t.id",
}
_DEFAULT = {
    "liked": "l.liked_at DESC, t.id DESC",
    "recent": "p.last_played_at DESC, t.id DESC",
    "playlist": "playlist_position, t.id",
    "album": _DISC,
}


def _fold(value: str | None) -> str:
    # SQLite's built-in NOCASE only folds ASCII.
    return unicodedata.normalize("NFC", value or "").casefold()


def _groups(
    conn: sqlite3.Connection, albums: bool, q: str, limit: int, offset: int,
) -> dict[str, Any]:
    conn.create_function("fold", 1, _fold, deterministic=True)
    if albums:
        audio = f"audio AS ({_AUDIO})"
        fields = """t.album_id AS id, min(t.album_title) AS title,
                    min(t.album_artist) AS artist, min(t.year) AS year"""
        group = "WHERE t.album_id IS NOT NULL GROUP BY t.album_id"
        order = "fold(title), fold(artist), id"
    else:
        # Materialize only the columns needed here. Otherwise SQLite parses
        # each track's performer tags again for grouping, display and search.
        search_fields = ", title, display_title, album_title, album_artist" if q.strip() else ""
        audio = f"""audio AS MATERIALIZED (
            SELECT id, artist, duration_seconds, has_cover{search_fields} FROM ({_AUDIO})
        )"""
        fields = "min(t.artist) AS name"
        group = "GROUP BY fold(t.artist)"
        order = "fold(name)"
    # Filter whole groups after aggregating. Searching by a single song must
    # still show the full album count and running time.
    if q.strip():
        group += f" HAVING max({_SEARCH})"
    params = {"q": _fold(q.strip()), "limit": limit, "offset": offset}
    rows = conn.execute(
        f"""WITH {audio}, grouped AS (
                SELECT {fields}, count(*) AS count, total(t.duration_seconds) AS duration_seconds,
                       coalesce(min(t.id) FILTER (WHERE t.has_cover OR
                         EXISTS (SELECT 1 FROM video_posters WHERE video_id=t.id) OR
                         EXISTS (SELECT 1 FROM media_inspections WHERE video_id=t.id AND art_index IS NOT NULL)
                       ), min(t.id)) AS cover_id
                FROM audio t {group}
            )
            SELECT grouped.*, count(*) OVER () AS total,
                   (SELECT thumbnail_version FROM videos WHERE id=grouped.cover_id) AS thumbnail_version
            FROM grouped
            ORDER BY {order} LIMIT :limit OFFSET :offset""",
        params,
    ).fetchall()
    total = rows[0]["total"] if rows else 0
    if not rows and offset:
        total = conn.execute(
            f"WITH {audio} SELECT count(*) FROM (SELECT 1 FROM audio t {group})",
            params,
        ).fetchone()[0]
    items = [dict(row) for row in rows]
    for item in items:
        del item["total"]
    return {"items": items, "total": total}


def _selection(
    conn: sqlite3.Connection, query: TrackQuery, viewer: str,
) -> tuple[str, str, dict[str, Any]]:
    """One ordering and authorization check for both pages and queue snapshots."""
    conn.create_function("fold", 1, _fold, deterministic=True)
    conn.execute("BEGIN")
    params = {"viewer": viewer, "playlist": query.playlist, "album": query.album,
              "artist": _fold(query.artist.strip()), "q": _fold(query.q.strip())}
    view, sort = query.view, query.sort
    filters = [_SEARCH] if params["q"] else []
    joins = ""
    if view == "album":
        if not query.album:
            raise HTTPException(422, "Choose an album")
        filters.append("t.album_id=:album")
    elif view == "artist":
        if not params["artist"]:
            raise HTTPException(422, "Choose an artist")
        filters.append("fold(t.artist)=:artist")
    elif view == "playlist":
        if query.playlist is None:
            raise HTTPException(422, "Choose a playlist")
        if not conn.execute(
            "SELECT 1 FROM music_playlists WHERE id=:playlist AND viewer=:viewer", params,
        ).fetchone():
            raise HTTPException(404, "Playlist not found")
        # Visible positions are stable across paging, filtering and sorting,
        # even if a playlist contains a track that is no longer available.
        joins = f"""JOIN (
            SELECT v.id, row_number() OVER (ORDER BY mt.position, v.id) AS playlist_position
            FROM music_playlist_tracks mt JOIN videos v ON v.id=mt.video_id
            WHERE mt.playlist_id=:playlist AND {AUDIO_SQL}
        ) m ON m.id=t.id"""
    elif view == "liked":
        joins = "JOIN music_likes l ON l.video_id=t.id AND l.viewer=:viewer"
    elif view == "recent":
        joins = "JOIN playback p ON p.video_id=t.id AND p.viewer=:viewer"
    where = "WHERE " + " AND ".join(filters) if filters else ""
    order = _DEFAULT.get(view, _ORDER["artist"]) if sort == "default" else _ORDER[sort]
    source = f"FROM audio t {joins} {where}"
    return source, order, params


def _songs(
    conn: sqlite3.Connection, page: str, params: dict[str, Any], *,
    order: str = "t.id", playlist: bool = False,
) -> list[dict[str, Any]]:
    """Fetch playback and other viewer state only for the selected page."""
    position = ", t.playlist_position" if playlist else ""
    rows = conn.execute(
        f"""WITH audio AS ({_AUDIO}), page AS ({page})
            SELECT t.id, t.artist, t.album_artist, t.album_title, t.album_id, t.disc,
                   t.track, t.year, t.edited {position},
                   v.extractor, v.media_id, v.source_url, v.title, v.display_title,
                   v.creator_id, c.name AS creator_name, v.upload_date, v.duration_seconds,
                   v.thumbnail_url, v.thumbnail_version, v.thumbnail_path IS NOT NULL AS has_local_cover,
                   v.media_format, v.file_size_bytes, v.favorite, v.favorited_at, v.status,
                   v.imported, v.discovered_at, v.downloaded_at, v.updated_at,
                   l.video_id IS NOT NULL AS liked, {PLAYBACK_COLUMNS}
            FROM page t JOIN videos v ON v.id=t.id LEFT JOIN creators c ON c.id=v.creator_id
            LEFT JOIN music_likes l ON l.video_id=v.id AND l.viewer=:viewer
            {VIEWER_JOINS.replace('?', ':viewer')}
            ORDER BY {order}""",
        params,
    )
    return [dict(row, liked=bool(row["liked"]), edited=bool(row["edited"])) for row in rows]


def _edit_song(
    conn: sqlite3.Connection, viewer: str, video_id: int, body: SongEdit | None,
) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute(
        f"SELECT title FROM videos v WHERE v.id=? AND {AUDIO_SQL}", (video_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Song not found")
    title = body.title if body and body.title != row["title"] else None
    conn.execute(
        "UPDATE videos SET display_title=?, updated_at=? WHERE id=?", (title, utc_now(), video_id),
    )
    if body is None:
        conn.execute("DELETE FROM music_overrides WHERE video_id=?", (video_id,))
    else:
        album = " ".join((body.album_title or "").split()) or None
        album_artist = body.album_artist or (body.artist if album else None)
        if album_artist:
            album_artist = " ".join(album_artist.split())
        album_id = album_identifier(album_artist, album) if album_artist and album else None
        conn.execute(
            """INSERT INTO music_overrides(
                   video_id, artist, album_id, album_title, album_artist, year, disc, track
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(video_id) DO UPDATE SET
                   artist=excluded.artist, album_id=excluded.album_id, album_title=excluded.album_title,
                   album_artist=excluded.album_artist, year=excluded.year, disc=excluded.disc, track=excluded.track""",
            (video_id, body.artist, album_id, album, album_artist, body.year,
             body.disc or (1 if album else None), body.track),
        )
    return _songs(conn, "SELECT * FROM audio WHERE id=:id", {"id": video_id, "viewer": viewer})[0]


def install_music(
    app: FastAPI,
    viewer_key: Callable[[Request], str],
    public_video: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    db = app.state.database

    @app.put("/api/music/tracks/{video_id}/metadata")
    def edit(request: Request, video_id: CatalogId, body: SongEdit) -> dict[str, Any]:
        with db.connect() as conn:
            return public_video(_edit_song(conn, viewer_key(request), video_id, body))

    @app.delete("/api/music/tracks/{video_id}/metadata")
    def reset(request: Request, video_id: CatalogId) -> dict[str, Any]:
        with db.connect() as conn:
            return public_video(_edit_song(conn, viewer_key(request), video_id, None))

    @app.get("/api/music/summary")
    def summary(request: Request) -> dict[str, Any]:
        with db.connect() as conn:
            conn.create_function("fold", 1, _fold, deterministic=True)
            row = conn.execute(
                f"""WITH audio AS ({_AUDIO})
                    SELECT count(*) AS tracks, count(DISTINCT t.album_id) AS albums,
                           count(DISTINCT fold(t.artist)) AS artists, count(l.video_id) AS liked,
                           total(t.duration_seconds) AS duration_seconds
                    FROM audio t LEFT JOIN music_likes l ON l.video_id=t.id AND l.viewer=?""",
                (viewer_key(request),),
            ).fetchone()
        return dict(row)

    @app.get("/api/music/albums")
    def albums(q: Search = "", limit: PageSize = 24, offset: Offset = 0) -> dict[str, Any]:
        with db.connect() as conn:
            return _groups(conn, True, q, limit, offset)

    @app.get("/api/music/artists")
    def artists(q: Search = "", limit: PageSize = 24, offset: Offset = 0) -> dict[str, Any]:
        with db.connect() as conn:
            return _groups(conn, False, q, limit, offset)

    @app.get("/api/music/tracks")
    def tracks(request: Request, query: Annotated[TrackPage, Query()]) -> dict[str, Any]:
        with db.connect() as conn:
            source, order, params = _selection(conn, query, viewer_key(request))
            count, seconds = conn.execute(
                f"WITH audio AS ({_AUDIO}) SELECT count(*), total(t.duration_seconds) {source}",
                params,
            ).fetchone()
            rows = []
            if query.offset < count:
                position = ", m.playlist_position" if query.view == "playlist" else ""
                params.update(limit=query.limit, offset=query.offset)
                rows = _songs(
                    conn,
                    f"SELECT t.*{position} {source} ORDER BY {order} LIMIT :limit OFFSET :offset",
                    params, order=order, playlist=query.view == "playlist",
                )
        return {"items": [public_video(row) for row in rows], "total": count, "duration_seconds": seconds}

    @app.get("/api/music/order")
    def queue_order(request: Request, query: Annotated[TrackQuery, Query()]) -> dict[str, list[int]]:
        # Freeze the order once. Starting playback can already change the Recent
        # view while the browser is fetching metadata for subsequent songs.
        with db.connect() as conn:
            source, order, params = _selection(conn, query, viewer_key(request))
            rows = conn.execute(
                f"WITH audio AS ({_AUDIO}) SELECT t.id {source} ORDER BY {order}", params,
            )
            return {"ids": [row[0] for row in rows]}

    @app.post("/api/music/resolve")
    def resolve(request: Request, body: SongIds) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(body.video_ids))
        if not ids:
            return []
        with db.connect() as conn:
            rows = _songs(
                conn,
                "SELECT * FROM audio WHERE id IN (SELECT value FROM json_each(:ids))",
                {"viewer": viewer_key(request), "ids": json.dumps(ids)},
            )
        by_id = {row["id"]: row for row in rows}
        return [public_video(by_id[key]) for key in ids if key in by_id]
