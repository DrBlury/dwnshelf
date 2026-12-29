"""A viewer's most recent listening queue, independent of shared playlists."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .music_lists import AUDIO_SQL, TrackId

Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ListeningPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: Revision
    index: int = Field(ge=0, lt=50000)
    seconds: float = Field(ge=0, allow_inf_nan=False)
    shuffle: StrictBool
    repeat: Literal["off", "one", "all"]


class ListeningQueue(ListeningPosition):
    video_ids: list[TrackId] = Field(min_length=1, max_length=50000)


def install_music_resume(app: FastAPI, viewer_key: Callable[[Request], str]) -> None:
    db = app.state.database
    path = "/api/music/resume"

    @app.get(path)
    def resume(request: Request, full: bool = False) -> dict[str, Any] | None:
        with db.connect() as conn:
            saved = conn.execute(
                "SELECT * FROM music_resume WHERE viewer=?", (viewer_key(request),)
            ).fetchone()
            if not saved:
                return None
            # Fall forward to the next playable song when files have moved or been
            # removed. Resolve details on demand so no stale titles or paths persist.
            current = saved["queue_index"]
            ids = json.loads(saved["video_ids"])
            song = conn.execute(
                f"""SELECT v.id, coalesce(v.display_title, v.title) AS title, v.thumbnail_version
                    FROM videos v WHERE v.id=? AND {AUDIO_SQL}""", (ids[current],)
            ).fetchone()
            seconds = saved["seconds"]
            if not song:
                song = conn.execute(
                    f"""SELECT v.id, coalesce(v.display_title, v.title) AS title,
                               v.thumbnail_version, j.key AS position
                        FROM json_each(?) j JOIN videos v ON v.id=j.value WHERE {AUDIO_SQL}
                        ORDER BY j.key < ?, j.key LIMIT 1""", (saved["video_ids"], current),
                ).fetchone()
                if not song:
                    return None
                current = song["position"]
                seconds = 0
            return {
                "revision": saved["revision"], "index": current, "count": len(ids),
                "id": song["id"], "title": song["title"], "seconds": seconds,
                "thumbnail_version": song["thumbnail_version"],
                "shuffle": bool(saved["shuffle"]), "repeat": saved["repeat_mode"],
                **({"video_ids": ids} if full else {}),
            }

    @app.put(path)
    def save_queue(request: Request, body: ListeningQueue) -> dict[str, bool]:
        if body.index >= len(body.video_ids):
            raise HTTPException(422, "Choose a song in the queue")
        ids = json.dumps(body.video_ids, separators=(",", ":"))
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            count = conn.execute(
                f"""SELECT count(*) FROM json_each(?) j JOIN videos v ON v.id=j.value
                    WHERE {AUDIO_SQL}""", (ids,),
            ).fetchone()[0]
            if count != len(body.video_ids):
                raise HTTPException(409, "Some songs are no longer available")
            conn.execute(
                """INSERT INTO music_resume
                    (viewer, revision, video_ids, queue_index, seconds, shuffle, repeat_mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(viewer) DO UPDATE SET revision=excluded.revision,
                    video_ids=excluded.video_ids, queue_index=excluded.queue_index,
                    seconds=excluded.seconds, shuffle=excluded.shuffle, repeat_mode=excluded.repeat_mode""",
                (viewer_key(request), body.revision, ids, body.index, body.seconds, body.shuffle, body.repeat),
            )
        return {"saved": True}

    @app.patch(path)
    def update_position(request: Request, body: ListeningPosition) -> dict[str, bool]:
        # A late checkpoint from an older tab must not move a newer queue.
        with db.connect() as conn:
            changed = conn.execute(
                """UPDATE music_resume SET queue_index=?, seconds=?, shuffle=?, repeat_mode=?
                   WHERE viewer=? AND revision=? AND json_array_length(video_ids)>?""",
                (body.index, body.seconds, body.shuffle, body.repeat, viewer_key(request),
                 body.revision, body.index),
            ).rowcount
        return {"saved": bool(changed)}

    @app.delete(path)
    def forget(request: Request, revision: Revision) -> dict[str, bool]:
        with db.connect() as conn:
            changed = conn.execute(
                "DELETE FROM music_resume WHERE viewer=? AND revision=?",
                (viewer_key(request), revision),
            ).rowcount
        return {"deleted": bool(changed)}
