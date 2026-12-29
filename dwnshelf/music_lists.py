"""Private likes and ordered playlists for locally available audio."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from .catalog_api import MAX_DATABASE_INTEGER, CatalogId
from .formats import FORMAT_GROUPS

# Keep membership and browsing in sync, including files without album tags.
_AUDIO_FORMATS = ", ".join(f"'{fmt}'" for fmt in FORMAT_GROUPS["audio"])
AUDIO_SQL = f"v.status='available' AND v.media_format IN ({_AUDIO_FORMATS})"


PlaylistName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$")
]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^[^\x00]*$")
]
TrackId = Annotated[int, Field(strict=True, ge=1, le=MAX_DATABASE_INTEGER)]


class MusicChange(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreatePlaylist(MusicChange):
    name: PlaylistName
    description: Description = ""
    video_ids: list[TrackId] = Field(default_factory=list, max_length=500)


class EditPlaylist(MusicChange):
    name: PlaylistName | None = None
    description: Description | None = None


class AddTracks(MusicChange):
    video_ids: list[TrackId] = Field(min_length=1, max_length=500)


class MoveTrack(MusicChange):
    position: Annotated[int, Field(strict=True, ge=1, le=MAX_DATABASE_INTEGER)]


class LikeTrack(MusicChange):
    liked: StrictBool


def _playlists(
    conn: sqlite3.Connection, viewer: str, playlist_id: int | None = None,
) -> list[dict[str, Any]]:
    """Only playable tracks contribute to the count, duration and first cover."""
    by_id = "AND p.id=?" if playlist_id is not None else ""
    rows = conn.execute(
        f"""WITH lists AS (
            SELECT p.id, p.name, p.description, p.updated_at, COUNT(v.id) AS count,
                COALESCE(SUM(v.duration_seconds), 0) AS duration_seconds,
                (SELECT v.id FROM music_playlist_tracks t JOIN videos v ON v.id=t.video_id
                 WHERE t.playlist_id=p.id AND {AUDIO_SQL}
                 ORDER BY t.position, t.video_id LIMIT 1) AS cover_id
            FROM music_playlists p
            LEFT JOIN music_playlist_tracks t ON t.playlist_id=p.id
            LEFT JOIN videos v ON v.id=t.video_id AND {AUDIO_SQL}
            WHERE p.viewer=? {by_id}
            GROUP BY p.id
        )
        SELECT lists.*, COALESCE(cover.thumbnail_version, 0) AS thumbnail_version
        FROM lists LEFT JOIN videos cover ON cover.id=lists.cover_id
        ORDER BY lists.updated_at DESC, lists.id DESC""",
        (viewer, playlist_id) if by_id else (viewer,),
    )
    return [dict(row) for row in rows]


def _require_audio(conn: sqlite3.Connection, ids: list[int]) -> None:
    placeholders = ",".join("?" for _ in ids)
    count = conn.execute(
        f"SELECT COUNT(*) FROM videos v WHERE v.id IN ({placeholders}) AND {AUDIO_SQL}", ids,
    ).fetchone()[0]
    if count != len(ids):
        raise HTTPException(404, "One or more songs are no longer available")


def _append_tracks(conn: sqlite3.Connection, playlist_id: int, video_ids: list[int]) -> None:
    if not video_ids:
        return
    ids = list(dict.fromkeys(video_ids))
    _require_audio(conn, ids)
    existing = {
        row[0] for row in conn.execute(
            "SELECT video_id FROM music_playlist_tracks WHERE playlist_id=? "
            f"AND video_id IN ({','.join('?' for _ in ids)})",
            (playlist_id, *ids),
        )
    }
    last = conn.execute(
        "SELECT COALESCE(MAX(position), 0) FROM music_playlist_tracks WHERE playlist_id=?",
        (playlist_id,),
    ).fetchone()[0]
    new = (key for key in ids if key not in existing)
    conn.executemany(
        "INSERT INTO music_playlist_tracks(playlist_id, video_id, position) VALUES (?, ?, ?)",
        ((playlist_id, key, i) for i, key in enumerate(new, start=last + 1)),
    )


def _move_track(conn: sqlite3.Connection, playlist_id: int, video_id: int, position: int) -> None:
    # A missing file may leave a gap in the stored order. Interpret positions
    # against the same available songs that the listener sees in the playlist.
    members = (
        "SELECT t.position FROM music_playlist_tracks t JOIN videos v ON v.id=t.video_id "
        f"WHERE t.playlist_id=? AND {AUDIO_SQL}"
    )
    previous = conn.execute(members + " AND v.id=?", (playlist_id, video_id)).fetchone()
    destination = conn.execute(
        members + " ORDER BY t.position, t.video_id LIMIT 1 OFFSET ?", (playlist_id, position - 1),
    ).fetchone()
    if not previous or not destination:
        raise HTTPException(404, "Song or position unavailable. Refresh the playlist.")
    old, new = previous[0], destination[0]
    if old == new:
        return
    conn.execute(
        """UPDATE music_playlist_tracks
           SET position=CASE WHEN video_id=? THEN ? ELSE position+? END
           WHERE playlist_id=? AND position BETWEEN ? AND ?""",
        (video_id, new, 1 if old > new else -1, playlist_id, min(old, new), max(old, new)),
    )


def install_music_lists(app: FastAPI, viewer_key: Callable[[Request], str]) -> None:
    db = app.state.database
    base = "/api/music/playlists"
    playlist = base + "/{playlist_id}"
    tracks = playlist + "/tracks"
    song = tracks + "/{video_id}"

    @contextmanager
    def editing(viewer: str, playlist_id: int) -> Iterator[sqlite3.Connection]:
        # Claim the write transaction and check ownership before reading or
        # changing membership. Any later validation failure rolls back the touch.
        with db.connect() as conn:
            if not conn.execute(
                "UPDATE music_playlists SET updated_at=? WHERE id=? AND viewer=?",
                (datetime.now(UTC).isoformat(), playlist_id, viewer),
            ).rowcount:
                raise HTTPException(404, "Playlist not found")
            yield conn

    @app.get(base)
    def list_playlists(request: Request) -> list[dict[str, Any]]:
        with db.connect() as conn:
            return _playlists(conn, viewer_key(request))

    @app.post(base, status_code=201)
    def create_playlist(request: Request, body: CreatePlaylist) -> dict[str, Any]:
        viewer = viewer_key(request)
        with db.connect() as conn:
            try:
                playlist_id = conn.execute(
                    "INSERT INTO music_playlists(viewer, name, description, updated_at) VALUES (?, ?, ?, ?)",
                    (viewer, body.name, body.description, datetime.now(UTC).isoformat()),
                ).lastrowid
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "You already have a playlist with that name") from exc
            _append_tracks(conn, playlist_id, body.video_ids)
            return _playlists(conn, viewer, playlist_id)[0]

    @app.patch(playlist)
    def edit_playlist(request: Request, playlist_id: CatalogId, body: EditPlaylist) -> dict[str, Any]:
        if body.name is None and body.description is None:
            raise HTTPException(422, "Enter a playlist name or description")
        viewer = viewer_key(request)
        with editing(viewer, playlist_id) as conn:
            try:
                conn.execute(
                    "UPDATE music_playlists SET name=COALESCE(?, name), description=COALESCE(?, description) "
                    "WHERE id=? AND viewer=?",
                    (body.name, body.description, playlist_id, viewer),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "You already have a playlist with that name") from exc
            return _playlists(conn, viewer, playlist_id)[0]

    @app.delete(playlist)
    def delete_playlist(request: Request, playlist_id: CatalogId) -> dict[str, bool]:
        with db.connect() as conn:
            if not conn.execute(
                "DELETE FROM music_playlists WHERE id=? AND viewer=?", (playlist_id, viewer_key(request)),
            ).rowcount:
                raise HTTPException(404, "Playlist not found")
        return {"deleted": True}

    @app.post(tracks)
    def add_tracks(request: Request, playlist_id: CatalogId, body: AddTracks) -> dict[str, Any]:
        viewer = viewer_key(request)
        with editing(viewer, playlist_id) as conn:
            _append_tracks(conn, playlist_id, body.video_ids)
            return _playlists(conn, viewer, playlist_id)[0]

    @app.delete(song)
    def remove_track(request: Request, playlist_id: CatalogId, video_id: CatalogId) -> dict[str, Any]:
        viewer = viewer_key(request)
        with editing(viewer, playlist_id) as conn:
            if not conn.execute(
                "DELETE FROM music_playlist_tracks WHERE playlist_id=? AND video_id=?",
                (playlist_id, video_id),
            ).rowcount:
                raise HTTPException(404, "Song not found in this playlist")
            return _playlists(conn, viewer, playlist_id)[0]

    @app.put(song)
    def move_track(
        request: Request, playlist_id: CatalogId, video_id: CatalogId, body: MoveTrack,
    ) -> dict[str, Any]:
        viewer = viewer_key(request)
        with editing(viewer, playlist_id) as conn:
            _move_track(conn, playlist_id, video_id, body.position)
            return _playlists(conn, viewer, playlist_id)[0]

    @app.put("/api/music/likes/{video_id}")
    def like_track(request: Request, video_id: CatalogId, body: LikeTrack) -> dict[str, bool]:
        viewer = viewer_key(request)
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _require_audio(conn, [video_id])
            if body.liked:
                conn.execute(
                    "INSERT OR IGNORE INTO music_likes(viewer, video_id, liked_at) VALUES (?, ?, ?)",
                    (viewer, video_id, datetime.now(UTC).isoformat()),
                )
            else:
                conn.execute("DELETE FROM music_likes WHERE viewer=? AND video_id=?", (viewer, video_id))
        return {"liked": body.liked}
