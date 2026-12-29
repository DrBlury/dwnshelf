"""Viewer and curation endpoints."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .catalog import Catalog, fit_mix
from .formats import FileFilter
from .series import next_episodes, series_page

MAX_DATABASE_INTEGER = 2**63 - 1
CatalogId = Annotated[int, Field(ge=1, le=MAX_DATABASE_INTEGER)]
Curation = Literal[
    "", "unfiled", "untagged", "missing_cover", "missing_length", "missing_summary"
]
WatchState = Literal["", "unplayed", "in_progress", "watched", "history"]
VideoSort = Literal[
    "newest",
    "oldest",
    "creator",
    "title",
    "downloaded",
    "shortest",
    "longest",
    "favorited",
    "played",
    "saved",
    "largest",
    "collection",
]
Tag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^,\x00-\x1f]+$"
    ),
]


HomeShelf = Literal["continue", "later", "pinned", "recent", "episodes", "collections", "favorites"]


class HomeLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    featured: bool = True
    activity: bool = True
    shelves: list[HomeShelf] = Field(
        default_factory=lambda: [
            "continue",
            "later",
            "pinned",
            "recent",
            "episodes",
            "collections",
            "favorites",
        ],
        max_length=7,
    )

    @field_validator("shelves")
    @classmethod
    def unique_shelves(cls, shelves: list[HomeShelf]) -> list[HomeShelf]:
        if len(set(shelves)) != len(shelves):
            raise ValueError("A shelf can only appear once")
        return shelves


class Selection(BaseModel):
    video_ids: list[CatalogId] = Field(min_length=1, max_length=500)


class SelectionAction(Selection):
    action: Literal["favorite", "unfavorite", "watched", "unplayed"]


class SaveForLater(Selection):
    saved: bool


class Bookmark(BaseModel):
    position_ms: int = Field(ge=0, le=7 * 86400 * 1000)
    label: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
    ]


class EditNotes(BaseModel):
    synopsis: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
    tags: list[Tag] = Field(max_length=50)


class EditTags(Selection):
    action: Literal["add", "remove"]
    tags: list[Tag] = Field(min_length=1, max_length=50)


class ShelfFilters(BaseModel):
    """Match the bookmarkable Library controls. A shelf only holds playable items."""

    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=200, pattern=r"^[^\x00]*$")
    tag: str = Field(default="", max_length=100)
    creator: CatalogId | None = None
    source: CatalogId | None = None
    collection: CatalogId | None = None
    sort: VideoSort = "downloaded"
    watch: WatchState = ""
    curation: Curation = ""
    format: FileFilter = ""
    favorite: bool = False
    later: bool = False
    duration: str = Field(
        default="", pattern=r"^((min:(30|60|300|600|1800|3600))|(max:(30|60|300|600|900|1200|1800|2700|3600|5400|7200)))?$"
    )

    def options(self) -> dict[str, Any]:
        options = {
            "query": self.q,
            "tag": self.tag,
            "creator_id": self.creator,
            "source_id": self.source,
            "collection_id": self.collection,
            "sort": self.sort,
            "watch_state": self.watch,
            "watch_later": self.later,
            "favorite": self.favorite,
            "status": "available",
            "curation": self.curation,
            "file_format": self.format,
        }
        if self.duration:
            direction, seconds = self.duration.split(":")
            options[f"{direction}_duration_seconds"] = int(seconds)
        return options


class Mix(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(strict=True, ge=1, le=240)
    filters: ShelfFilters = Field(default_factory=ShelfFilters)


class EpisodeEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["set", "standalone", "auto"]
    title: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f]*$"
    )] | None = None
    season: Annotated[int, Field(strict=True, ge=0, le=9999)] | None = None
    number: Annotated[int, Field(strict=True, ge=1, le=99999)] | None = None


class Shelf(BaseModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    filters: ShelfFilters
    pinned: bool = False


def install_catalog(
    app: FastAPI,
    viewer_key: Callable[[Request], str],
    public_video: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    db = app.state.database
    catalog = Catalog(db)

    def available(video_id: int, viewer: str | None = None) -> dict[str, Any]:
        video = db.get_video(video_id, viewer=viewer)
        if not video or video["status"] != "available":
            raise HTTPException(404, "Video unavailable")
        return video

    @app.get("/api/library/report")
    def library_report(request: Request) -> dict[str, Any]:
        return db.library_report(viewer_key(request))

    @app.post("/api/library/mix")
    def build_mix(request: Request, body: Mix) -> list[dict[str, Any]]:
        seconds = body.minutes * 60
        candidates = db.list_videos(
            viewer=viewer_key(request), limit=256, mix_seconds=seconds,
            include_private=False, **body.filters.options(),
        )
        return [public_video(item) for item in fit_mix(candidates, seconds)]

    @app.post("/api/library/selection/preview")
    def preview_selection(request: Request, body: Selection) -> list[dict[str, Any]]:
        rows = db.list_videos(
            viewer=viewer_key(request), status="available", video_ids=body.video_ids,
            limit=len(body.video_ids), include_private=False,
        )
        by_id = {row["id"]: row for row in rows}
        return [public_video(by_id[key]) for key in dict.fromkeys(body.video_ids) if key in by_id]

    @app.get("/api/series")
    def series(
        request: Request,
        series: str | None = Query(None, pattern=r"^[a-f0-9]{24}$"),
        season: int | None = Query(None, ge=0, le=9999),
        start: CatalogId | None = None,
        q: str = Query("", max_length=200, pattern=r"^[^\x00]*$"),
        limit: int = Query(24, ge=1, le=500),
        offset: int = Query(0, ge=0, le=MAX_DATABASE_INTEGER),
    ) -> dict[str, Any]:
        result = series_page(
            db, viewer_key(request), series, season, q, limit=limit, offset=offset, start=start
        )
        if series:
            result["items"] = [public_video(item) for item in result["items"]]
        return result

    @app.put("/api/videos/{video_id}/episode")
    def edit_episode(video_id: CatalogId, body: EpisodeEdit) -> dict[str, bool]:
        data = None
        if body.mode == "set":
            if not body.title or body.season is None or body.number is None:
                raise HTTPException(422, "Enter a series, season and episode number")
            data = {"title": " ".join(body.title.split()), "season": body.season, "number": body.number}
        try:
            catalog.set_episode(video_id, data, automatic=body.mode == "auto")
        except LookupError as exc:
            raise HTTPException(404, "Title unavailable") from exc
        return {"ok": True}

    @app.get("/api/albums")
    def albums(
        request: Request,
        album: str | None = Query(None, pattern=r"^[a-f0-9]{24}$"),
        q: str = Query("", max_length=200, pattern=r"^[^\x00]*$"),
        limit: int = Query(24, ge=1, le=500),
        offset: int = Query(0, ge=0, le=MAX_DATABASE_INTEGER),
    ) -> dict[str, Any]:
        if not album:
            return catalog.albums(q, limit=limit, offset=offset)
        result = catalog.album_tracks(viewer_key(request), album, q, limit=limit, offset=offset)
        result["items"] = [public_video(item) for item in result["items"]]
        return result

    @app.get("/api/search")
    def search(
        request: Request,
        q: str = Query(min_length=1, max_length=200, pattern=r"^[^\x00]*$"),
    ) -> dict[str, Any]:
        viewer = viewer_key(request)
        query = q.strip()
        if not query:
            raise HTTPException(422, "Enter a search term")
        videos = db.list_videos(
            viewer=viewer,
            query=query,
            status="available",
            limit=6,
            include_private=False,
        )
        return {
            "videos": [public_video(item) for item in videos],
            **catalog.search(viewer, query),
        }

    @app.get("/api/videos/{video_id}/details")
    def details(request: Request, video_id: CatalogId) -> dict[str, Any]:
        viewer = viewer_key(request)
        video = available(video_id, viewer)
        info = catalog.details(viewer, video)
        info["related"] = [public_video(item) for item in info["related"]]
        return {"video": public_video(video), **info}

    @app.put("/api/videos/{video_id}/notes")
    def update_notes(video_id: CatalogId, body: EditNotes) -> dict[str, bool]:
        try:
            catalog.edit_notes(
                [video_id], synopsis=body.synopsis, tags=body.tags, action="replace"
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"saved": True}

    @app.put("/api/tags")
    def change_tags(body: EditTags) -> dict[str, bool]:
        try:
            catalog.edit_notes(body.video_ids, tags=body.tags, action=body.action)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"saved": True}

    @app.put("/api/library/selection")
    def update_selection(request: Request, body: SelectionAction) -> dict[str, int]:
        try:
            catalog.apply_selection(viewer_key(request), body.video_ids, body.action)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"count": len(set(body.video_ids))}

    @app.put("/api/watch-later")
    def watch_later(request: Request, body: SaveForLater) -> dict[str, bool]:
        try:
            catalog.watch_later(viewer_key(request), body.video_ids, body.saved)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"saved": body.saved}

    @app.put("/api/videos/{video_id}/bookmarks")
    def bookmark(
        request: Request, video_id: CatalogId, body: Bookmark
    ) -> dict[str, int]:
        try:
            bookmark_id = catalog.save_bookmark(
                viewer_key(request), video_id, body.position_ms, body.label
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"id": bookmark_id}

    @app.delete("/api/bookmarks/{bookmark_id}")
    def delete_bookmark(request: Request, bookmark_id: CatalogId) -> dict[str, int]:
        if not catalog.delete_bookmark(viewer_key(request), bookmark_id):
            raise HTTPException(404, "Bookmark not found")
        return {"id": bookmark_id}

    @app.get("/api/bookmarks")
    def bookmarks(
        request: Request,
        q: str = Query(default="", max_length=200),
        limit: int = Query(default=30, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=MAX_DATABASE_INTEGER),
    ) -> dict[str, Any]:
        return catalog.bookmarks(viewer_key(request), q, limit, offset)

    @app.get("/api/shelves")
    def shelves(request: Request, home: bool = False) -> list[dict[str, Any]]:
        viewer = viewer_key(request)
        views = catalog.saved_views(viewer)
        if home:
            views = [view for view in views if view["pinned"]]
            for view in views:
                filters = ShelfFilters.model_validate(view["filters"])
                videos = db.list_videos(
                    viewer=viewer, limit=12, include_private=False, **filters.options()
                )
                view["items"] = [public_video(item) for item in videos]
        return views

    @app.get("/api/home")
    def home(request: Request) -> dict[str, Any]:
        """One bounded response for the signed-in viewer's visible shelves."""
        viewer = viewer_key(request)
        layout = HomeLayout.model_validate(catalog.home_layout(viewer))
        visible = layout.shelves

        def videos(limit: int = 12, **filters: Any) -> list[dict[str, Any]]:
            rows = db.list_videos(
                viewer=viewer,
                limit=limit,
                status="available",
                include_private=False,
                **filters,
            )
            return [public_video(item) for item in rows]

        # A single recent item distinguishes an empty catalog from all shelves hidden.
        limit = 12 if "recent" in visible else (5 if layout.featured else 1)
        return {
            "layout": layout.model_dump(),
            "recent": videos(limit),
            "episodes": next_episodes(db, viewer) if "episodes" in visible else [],
            "continue": videos(watch_state="in_progress", sort="played")
            if "continue" in visible
            else [],
            "later": videos(watch_later=True, sort="saved")
            if "later" in visible
            else [],
            "pinned": shelves(request, home=True) if "pinned" in visible else [],
            "collections": db.list_collections(limit=12)
            if "collections" in visible
            else [],
            "favorites": videos(favorite=True, sort="favorited")
            if "favorites" in visible
            else [],
        }

    @app.put("/api/home/layout")
    def set_home_layout(request: Request, body: HomeLayout) -> HomeLayout:
        catalog.set_home_layout(viewer_key(request), body.model_dump())
        return body

    @app.post("/api/shelves", status_code=201)
    def create_shelf(request: Request, body: Shelf) -> dict[str, int]:
        return save_shelf(request, body, None)

    @app.put("/api/shelves/{view_id}")
    def update_shelf(
        request: Request, body: Shelf, view_id: CatalogId
    ) -> dict[str, int]:
        return save_shelf(request, body, view_id)

    def save_shelf(
        request: Request, body: Shelf, view_id: int | None
    ) -> dict[str, int]:
        try:
            saved_id = catalog.save_view(
                viewer_key(request),
                body.name,
                body.filters.model_dump(exclude_defaults=True),
                body.pinned,
                view_id,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"id": saved_id}

    @app.delete("/api/shelves/{view_id}")
    def delete_shelf(request: Request, view_id: CatalogId) -> dict[str, int]:
        if not catalog.delete_view(viewer_key(request), view_id):
            raise HTTPException(404, "Shelf not found")
        return {"id": view_id}
