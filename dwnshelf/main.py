from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import re
import time
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from . import __version__
from .auth import install_authentication, render_login_html
from .catalog_api import (
    MAX_DATABASE_INTEGER,
    CatalogId,
    Curation,
    Selection,
    VideoSort,
    WatchState,
    install_catalog,
)
from .compatibility import CopyError, LocalMedia
from .config import Config
from .db import Database, SourceDeletedError
from .formats import FORMAT_GROUPS, MEDIA_EXTENSIONS, FileFilter
from .importer import parse_ytdl_sub_yaml, read_import_file
from .music import install_music
from .music_import import install_music_import
from .music_lists import install_music_lists
from .music_resume import install_music_resume
from .service import DwnshelfService, PreviewBusyError
from .track_api import install_tracks
from .ytdlp import thumbnail_url, validate_public_url

THUMBNAIL_PLACEHOLDER = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 9">
<rect width="16" height="9" fill="#191c24"/><path d="m6.5 3 4 1.5-4 1.5z" fill="#6f788a"/>
</svg>"""



class AddSourceRequest(BaseModel):
    url: str = Field(min_length=8, max_length=4096)
    auto_download: bool = True
    category: Literal["standard", "collection"] = "standard"
    plugin_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern="^[a-z0-9][a-z0-9-]*$",
    )


class ImportRequest(BaseModel):
    yaml_text: str | None = Field(default=None, max_length=5_000_000)
    server_path: str | None = Field(default=None, max_length=4096)
    auto_download: bool = False


class SettingsRequest(BaseModel):
    download_format: str = Field(min_length=1, max_length=500)
    write_subtitles: bool = False
    sync_interval_hours: float = Field(default=6, ge=0, le=720)


class SourceUpdateRequest(BaseModel):
    enabled: bool | None = None
    auto_download: bool | None = None


class VideoUpdateRequest(BaseModel):
    favorite: bool


class PosterRequest(BaseModel):
    position_ms: int = Field(ge=0, le=7 * 86400 * 1000)


class DisplayTitleRequest(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] | None


class PlaybackRequest(BaseModel):
    position_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    watched: bool = False


class CollectionPosition(BaseModel):
    position: int = Field(ge=1, le=MAX_DATABASE_INTEGER)


class CollectionName(BaseModel):
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CreateCollection(CollectionName):
    video_ids: list[CatalogId] = Field(default_factory=list, max_length=500)


class CollectionMembership(BaseModel):
    action: Literal["add", "remove"]
    video_ids: list[CatalogId] = Field(min_length=1, max_length=500)


class CreatorMergeRequest(BaseModel):
    target_creator_id: CatalogId


class CreatorDeleteRequest(BaseModel):
    expected_video_count: int = Field(ge=0)
    expected_available_count: int = Field(ge=0)
    expected_source_count: int = Field(ge=0)
    review_token: str = Field(min_length=64, max_length=64, pattern="^[a-f0-9]{64}$")


class RepairRequest(BaseModel):
    video_ids: list[CatalogId] = Field(
        default_factory=list, max_length=500
    )
    duration_mode: Literal["none", "missing", "refresh"] = "none"
    thumbnail_mode: Literal["none", "missing", "regenerate"] = "none"


class DeleteVideosRequest(BaseModel):
    video_ids: list[CatalogId] = Field(min_length=1, max_length=500)


class ConfirmVideoDeletion(DeleteVideosRequest):
    review_token: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class ShortCleanupRequest(BaseModel):
    max_duration_seconds: float = Field(gt=0, le=3600)
    expected_count: int = Field(ge=1)
    review_token: str = Field(min_length=64, max_length=64, pattern="^[a-f0-9]{64}$")


def _safe_public_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return validate_public_url(value)
    except ValueError:
        return None


def _public_video(video: dict[str, Any]) -> dict[str, Any]:
    result = dict(video)
    if title := result.pop("display_title", None):
        result["original_title"] = result["title"]
        result["title"] = title
    for key in (
        "file_path",
        "metadata_path",
        "raw_metadata_json",
        "art_index",
        "preview_kind",
        "description",
        "content_key",
        "creator_slug",
        "creator_directory",
    ):
        result.pop(key, None)
    result["source_url"] = _safe_public_url(result.get("source_url"))
    result["thumbnail_url"] = thumbnail_url(result)
    result.pop("thumbnail_path", None)
    if result.get("media_format") in FORMAT_GROUPS["audio"]:
        result["audio_format"] = True
    return result


def _public_source(source: dict[str, Any]) -> dict[str, Any]:
    result = dict(source)
    result.pop("metadata_json", None)
    result["url"] = _safe_public_url(result.get("url")) or ""
    return result


def _public_creator(creator: dict[str, Any]) -> dict[str, Any]:
    result = dict(creator)
    result.pop("directory_name", None)
    result["thumbnail_url"] = thumbnail_url(result)
    accounts = []
    for account in result.get("accounts") or []:
        public_account = dict(account)
        public_account["thumbnail_url"] = thumbnail_url(public_account)
        accounts.append(public_account)
    result["accounts"] = accounts
    return result


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    result = dict(job)
    result.pop("payload_json", None)
    result["has_local_cover"] = bool(result.pop("video_thumbnail_path", None))
    result["video_thumbnail_url"] = thumbnail_url(
        {"thumbnail_url": result.get("video_thumbnail_url")}
    )
    return result


def create_app(config: Config | None = None) -> FastAPI:
    app_config = config or Config.from_env()
    app_config.validate()
    app_config.ensure_directories()
    database = Database(app_config.database_path)
    database.initialize()
    service = DwnshelfService(app_config, database)
    plugins = service.plugins

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await service.start()
        yield
        await service.stop()

    app = FastAPI(
        title=app_config.site_name,
        description=app_config.site_description,
        version=__version__,
        lifespan=lifespan,
    )
    app.state.config = app_config
    app.state.database = database
    app.state.service = service
    app.state.plugins = plugins

    static_dir = Path(__file__).with_name("static")
    asset_version = hashlib.sha256(
        b"".join(
            path.read_bytes()
            for path in sorted(static_dir.rglob("*"))
            if path.is_file()
        )
    ).hexdigest()[:16]
    plugin_data = json.dumps(
        plugins.public_manifest(), ensure_ascii=False, separators=(",", ":")
    ).replace("<", "\\u003c")
    site_data = json.dumps(
        app_config.public_site_config(),
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    site_script = f'<script id="site-data" type="application/json">{site_data}</script>'
    template = (static_dir / "index.html").read_text(encoding="utf-8")
    # Only rewrite local assets in the trusted template, before inserting site data.
    versioned = re.sub(
        r'((?:src|href)="/static/[\w./-]+\.(?:js|css))"',
        rf'\1?v={asset_version}"',
        template,
    )
    index_html = (
        versioned.replace("{{SITE_NAME}}", escape(app_config.site_name))
        .replace("{{SITE_DESCRIPTION}}", escape(app_config.site_description, quote=True))
        .replace("<!-- DWNSHELF_SITE_DATA -->", site_script)
        .replace(
            "<!-- DWNSHELF_PLUGIN_DATA -->",
            f'<script id="plugin-data" type="application/json">{plugin_data}</script>',
        )
    )
    login_html = render_login_html(
        (static_dir / "login.html").read_text(encoding="utf-8"),
        app_config,
        asset_version,
    ).replace("<!-- DWNSHELF_SITE_DATA -->", site_script)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
    install_authentication(app, app_config, login_html=login_html)

    @app.middleware("http")
    async def cache_versioned_static_assets(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/") and response.status_code == 200:
            if request.query_params.get("v") == asset_version:
                response.headers["Cache-Control"] = (
                    "public, max-age=31536000, immutable"
                )
            else:
                response.headers["Cache-Control"] = "no-cache"
        return response

    derived_asset_cache = (
        "private, max-age=0, must-revalidate"
        if app_config.auth_enabled
        else "public, max-age=31536000, immutable"
    )
    derived_redirect_cache = (
        "private, max-age=0, must-revalidate"
        if app_config.auth_enabled
        else "public, max-age=300"
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "asset_version": asset_version,
            "worker_enabled": app_config.worker_enabled,
        }

    @app.get("/api/stats")
    def stats(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = (
            "private, max-age=0, must-revalidate"
            if app_config.auth_enabled
            else "private, max-age=15, stale-while-revalidate=45"
        )
        values = database.stats()
        usage = service.disk_usage_status()
        values.update(
            disk_free_bytes=usage["free"],
            disk_total_bytes=usage["total"],
        )
        return values

    @app.get("/api/cache")
    def cache_status() -> dict[str, Any]:
        return service.cache_status()

    @app.post("/api/cache/trim")
    async def trim_caches() -> dict[str, Any]:
        return await service.trim_caches()

    @app.get("/api/sources")
    def list_sources(
        q: str = Query(default="", max_length=200),
        mode: Literal["", "auto", "manual", "paused"] = "",
        status: str = Query(default="", max_length=30),
        category: Literal["standard", "collection"] | None = Query(default=None),
        plugin_id: str = Query(
            default="", max_length=100, pattern="^[a-z0-9-]*$"
        ),
        core_only: bool = Query(default=False),
        limit: Annotated[int, Query(ge=1, le=1000)] = 1000,
        offset: Annotated[int, Query(ge=0, le=MAX_DATABASE_INTEGER)] = 0,
        paginated: bool = Query(default=False),
    ) -> Any:
        source_filters = {
            "query": q, "mode": mode, "status": status, "category": category or "",
            "plugin_id": plugin_id, "core_only": core_only,
        }
        items = database.list_sources(
            limit=limit, offset=offset, include_private=False, **source_filters
        )
        public_items = [_public_source(item) for item in items]
        if not paginated:
            return public_items
        return {
            "items": public_items,
            "total": database.count_sources(**source_filters),
            "limit": limit,
            "offset": offset,
        }

    @app.post("/api/sources", status_code=202)
    def add_source(body: AddSourceRequest) -> dict[str, str]:
        try:
            url = validate_public_url(body.url)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        plugin_id = body.plugin_id
        category = body.category
        if plugin_id:
            collection = plugins.collection(plugin_id)
            if collection is None:
                raise HTTPException(status_code=422, detail="Source plugin is not enabled")
            category = collection.legacy_category or "standard"
        elif category != "standard":
            collection = plugins.collection_for_legacy_category(category)
            if collection is None:
                raise HTTPException(status_code=422, detail="Source plugin is not enabled")
            plugin_id = collection.plugin_id
        job_id = database.create_job(
            "discover_url",
            payload={
                "url": url,
                "auto_download": body.auto_download,
                "category": category,
                "plugin_id": plugin_id,
            },
            message="Waiting to inspect source",
            deduplicate=True,
        )
        return {"job_id": job_id, "status": "queued"}

    @app.post("/api/sources/sync", status_code=202)
    def sync_all_sources() -> dict[str, Any]:
        sources: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = database.list_sources(limit=1000, offset=offset)
            sources.extend(
                source
                for source in batch
                if source["enabled"]
                and plugins.source_is_enabled(source.get("plugin_id"))
            )
            if len(batch) < 1000:
                break
            offset += len(batch)
        job_ids = {
            database.create_job(
                "sync_source",
                source_id=int(source["id"]),
                message="Waiting to check for new videos",
                deduplicate=True,
            )
            for source in sources
        }
        return {"queued": len(job_ids), "source_count": len(sources), "status": "queued"}

    @app.post("/api/sources/retry-errors", status_code=202)
    def retry_inaccessible_sources() -> dict[str, Any]:
        sources: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = database.list_sources(limit=1000, offset=offset, status="error")
            sources.extend(
                source
                for source in batch
                if plugins.source_is_enabled(source.get("plugin_id"))
            )
            if len(batch) < 1000:
                break
            offset += len(batch)
        job_ids = {
            database.create_job(
                "sync_source",
                source_id=int(source["id"]),
                message="Waiting to retry inaccessible source",
                deduplicate=True,
            )
            for source in sources
        }
        return {"queued": len(job_ids), "source_count": len(sources), "status": "queued"}

    @app.post("/api/sources/{source_id}/sync", status_code=202)
    def sync_source(source_id: CatalogId) -> dict[str, str]:
        source = database.get_source(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")
        if not plugins.source_is_enabled(source.get("plugin_id")):
            raise HTTPException(status_code=409, detail="Source plugin is disabled")
        try:
            job_id = database.create_job(
                "sync_source",
                source_id=source_id,
                message="Waiting to refresh source",
                deduplicate=True,
            )
        except SourceDeletedError as exc:
            raise HTTPException(status_code=404, detail="Source not found") from exc
        return {"job_id": job_id, "status": "queued"}

    @app.patch("/api/sources/{source_id}")
    def update_source(source_id: CatalogId, body: SourceUpdateRequest) -> dict[str, Any]:
        values = body.model_dump(exclude_none=True)
        source = database.update_source(source_id, values)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")
        return _public_source(source)

    @app.delete("/api/sources/{source_id}")
    def delete_source(source_id: CatalogId) -> dict[str, Any]:
        source = database.delete_source(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")
        return _public_source(source)

    def viewer_key(request: Request) -> str:
        if not app_config.auth_enabled:
            return "local"
        identity = [app_config.oidc_issuer_url, request.session["user"]["sub"]]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    install_catalog(app, viewer_key, _public_video)
    install_music(app, viewer_key, _public_video)
    install_music_import(app, viewer_key)
    install_music_lists(app, viewer_key)
    install_music_resume(app, viewer_key)
    install_tracks(app, viewer_key)

    @app.get("/api/collections")
    def list_collections(
        video_id: int | None = Query(default=None, ge=1, le=MAX_DATABASE_INTEGER),
    ) -> list[dict[str, Any]]:
        return database.list_collections(video_id)

    def save_collection(**changes: Any) -> dict[str, int]:
        try:
            return {"id": database.save_collection(**changes)}
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/collections", status_code=201)
    def create_collection(body: CreateCollection) -> dict[str, int]:
        return save_collection(name=body.name, description=body.description, video_ids=body.video_ids)

    @app.patch("/api/collections/{collection_id}")
    def rename_collection(collection_id: CatalogId, body: CollectionName) -> dict[str, int]:
        return save_collection(
            collection_id=collection_id, name=body.name, description=body.description
        )

    @app.put("/api/collections/{collection_id}/videos")
    def change_membership(
        collection_id: CatalogId, body: CollectionMembership
    ) -> dict[str, int]:
        return save_collection(
            collection_id=collection_id, video_ids=body.video_ids, remove=body.action == "remove"
        )

    @app.patch("/api/collections/{collection_id}/videos/{video_id}")
    def move_collection_video(
        collection_id: CatalogId, video_id: CatalogId, body: CollectionPosition
    ) -> dict[str, int]:
        try:
            database.move_collection_video(collection_id, video_id, body.position)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"id": video_id, "position": body.position}

    @app.delete("/api/collections/{collection_id}")
    def delete_collection(collection_id: CatalogId) -> dict[str, int]:
        if not database.delete_collection(collection_id):
            raise HTTPException(status_code=404, detail="Collection not found")
        return {"id": collection_id}

    @app.get("/api/videos")
    def list_videos(
        request: Request,
        q: str = Query(default="", max_length=200),
        status: str = Query(default="", max_length=30),
        creator_id: int | None = Query(default=None, ge=1, le=MAX_DATABASE_INTEGER),
        tag: str = Query(default="", max_length=100),
        curation: Curation = "",
        file_format: FileFilter = "",
        min_duration_seconds: float | None = Query(default=None, gt=0, le=86400),
        max_duration_seconds: float | None = Query(default=None, gt=0, le=86400),
        pending_download: bool = Query(default=False),
        favorite: bool = Query(default=False),
        watch_state: WatchState = "",
        watch_later: bool = False,
        collection_id: int | None = Query(default=None, ge=1, le=MAX_DATABASE_INTEGER),
        exclude_collection_id: int | None = Query(default=None, ge=1, le=MAX_DATABASE_INTEGER),
        source_id: int | None = Query(default=None, ge=1, le=MAX_DATABASE_INTEGER),
        sort: VideoSort = "downloaded",
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0, le=MAX_DATABASE_INTEGER)] = 0,
        paginated: bool = Query(default=False),
    ) -> Any:
        filters = {
            "viewer": viewer_key(request),
            "watch_state": watch_state,
            "watch_later": watch_later,
            "collection_id": collection_id,
            "exclude_collection_id": exclude_collection_id,
            "source_id": source_id,
            "query": q,
            "status": status,
            "creator_id": creator_id,
            "tag": tag,
            "curation": curation,
            "file_format": file_format,
            "min_duration_seconds": min_duration_seconds,
            "max_duration_seconds": max_duration_seconds,
            "pending_download": pending_download,
            "favorite": favorite,
        }
        items = database.list_videos(
            **filters,
            sort=sort,
            limit=limit,
            offset=offset,
            include_private=False,
        )
        if pending_download:
            for video in items:
                service.hydrate_remote_details_in_background(video)
        public_items = [_public_video(item) for item in items]
        if not paginated:
            return public_items
        source = database.get_source(source_id) if source_id is not None else None
        return {
            "items": public_items,
            **({"source_title": source["title"]} if source else {}),
            "total": database.count_videos(**filters),
            "limit": limit,
            "offset": offset,
        }

    @app.patch("/api/videos/{video_id}")
    def update_video(request: Request, video_id: CatalogId, body: VideoUpdateRequest) -> dict[str, Any]:
        video = database.set_video_favorite(video_id, body.favorite, viewer=viewer_key(request))
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        return _public_video(video)

    @app.get("/api/videos/{video_id}")
    def get_video(request: Request, video_id: CatalogId) -> dict[str, Any]:
        video = database.get_video(video_id, viewer=viewer_key(request))
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        return _public_video(video)

    @app.put("/api/videos/{video_id}/title")
    def set_display_title(video_id: CatalogId, body: DisplayTitleRequest) -> dict[str, bool]:
        if not database.set_display_title(video_id, body.title):
            raise HTTPException(status_code=404, detail="Video unavailable")
        return {"saved": True}

    @app.put("/api/videos/{video_id}/playback")
    def save_playback(
        request: Request, video_id: CatalogId, body: PlaybackRequest
    ) -> dict[str, bool]:
        if body.position_seconds and (
            body.duration_seconds is None or body.position_seconds >= body.duration_seconds
        ):
            raise HTTPException(status_code=422, detail="Position must be within the video")
        if not database.save_playback(
            viewer_key(request), video_id, position=body.position_seconds,
            duration=body.duration_seconds, watched=body.watched,
        ):
            raise HTTPException(status_code=404, detail="Video unavailable")
        return {"saved": True}

    @app.get("/api/creators")
    def list_creators(response: Response) -> list[dict[str, Any]]:
        # This is the largest JSON response in the app. The frontend refreshes it at
        # most once per minute, so let older tabs and repeated reloads reuse it too.
        response.headers["Cache-Control"] = (
            "private, max-age=0, must-revalidate"
            if app_config.auth_enabled
            else "private, max-age=60, stale-while-revalidate=300"
        )
        return [_public_creator(creator) for creator in database.list_creators()]

    @app.post("/api/creators/{creator_id}/merge")
    def merge_creator(
        creator_id: CatalogId, body: CreatorMergeRequest
    ) -> dict[str, Any]:
        try:
            result = database.merge_creators(creator_id, body.target_creator_id)
            result["creator"] = _public_creator(result["creator"])
            return result
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/creators/{creator_id}/delete-preview")
    def preview_creator_deletion(creator_id: CatalogId) -> dict[str, Any]:
        preview = service.creator_deletion_preview(creator_id)
        if preview is None:
            raise HTTPException(status_code=404, detail="Creator not found")
        result = dict(preview)
        result["creator"] = _public_creator(result["creator"])
        result["samples"] = [_public_video(video) for video in result["samples"]]
        result["sources"] = [_public_source(source) for source in result["sources"]]
        return result

    @app.post("/api/creators/{creator_id}/delete", status_code=202)
    def delete_creator(
        creator_id: CatalogId, body: CreatorDeleteRequest
    ) -> dict[str, str]:
        preview = service.creator_deletion_preview(creator_id)
        if preview is None:
            raise HTTPException(status_code=404, detail="Creator not found")
        expected = (
            body.expected_video_count,
            body.expected_available_count,
            body.expected_source_count,
        )
        current = (
            int(preview["video_count"]),
            int(preview["available_count"]),
            int(preview["source_count"]),
        )
        if current != expected or body.review_token != preview["review_token"]:
            raise HTTPException(
                status_code=409,
                detail="The creator changed since review. Open the deletion preview again.",
            )
        creator_name = str(preview["creator"]["name"])
        job_id = database.create_job(
            "delete_videos",
            payload={
                "video_ids": preview["available_video_ids"],
                "creator_id": creator_id,
                "review_token": preview["review_token"],
            },
            message=f"Waiting to delete creator {creator_name}",
        )
        return {"job_id": job_id, "status": "queued"}

    @app.get("/api/tags")
    def list_tags(response: Response) -> list[dict[str, Any]]:
        response.headers["Cache-Control"] = (
            "private, max-age=0, must-revalidate"
            if app_config.auth_enabled
            else "private, max-age=60, stale-while-revalidate=300"
        )
        return database.list_tags()

    @app.get("/api/videos/{video_id}/stream")
    def stream_video(video_id: CatalogId, download: bool = False) -> FileResponse:
        video = database.get_video(video_id)
        if not video or video.get("status") != "available" or not video.get("file_path"):
            raise HTTPException(status_code=404, detail="Video is not available")
        path = Path(video["file_path"]).resolve()
        try:
            path.relative_to(app_config.library_dir.resolve())
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Video path is outside the library") from exc
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Video file is missing")
        media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        filename = None
        if download:
            title = video.get("display_title") or video["title"]
            safe_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title).strip(". ")[:80]
            suffix = path.suffix if path.suffix.lower() in MEDIA_EXTENSIONS else ".bin"
            filename = (safe_name or "video") + suffix
        return FileResponse(
            path,
            filename=filename,
            media_type=media_type,
            content_disposition_type="attachment" if download else "inline",
            headers={"Cache-Control": "private, max-age=0, must-revalidate"},
        )

    @app.exception_handler(CopyError)
    async def copy_error(_: Request, error: CopyError):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.get("/api/library/file-check")
    def file_check(
        matches: bool = False,
        offset: int = Query(default=0, ge=0, le=MAX_DATABASE_INTEGER),
        limit: int = Query(default=40, ge=0, le=100),
    ) -> dict[str, Any]:
        return service.file_review.report(matches, offset, limit)

    @app.post("/api/library/file-check", status_code=202)
    async def begin_file_check() -> dict[str, bool]:
        return {"started": service.file_review.begin()}

    @app.post("/api/library/file-check/cancel", status_code=202)
    async def cancel_file_check() -> dict[str, bool]:
        service.file_review.cancel()
        return {"requested": True}

    @app.get("/api/browser-copies")
    async def browser_copy_usage(usage: bool = True) -> dict[str, Any]:
        return await service.copies.summary(usage=usage)

    @app.delete("/api/browser-copies")
    async def clear_browser_copies() -> dict[str, Any]:
        await service.copies.clear_all()
        return await service.copies.summary()

    async def local_media(video_id: CatalogId) -> LocalMedia:
        try:
            return await asyncio.to_thread(service.copies.source, video_id)
        except CopyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/videos/{video_id}/browser-copy")
    async def browser_copy_state(video_id: CatalogId, inspect: bool = False) -> dict[str, Any]:
        source = await local_media(video_id)
        result = service.copies.status(source)
        if inspect:
            try:
                result["tracks"] = await service.copies.inspect(source)
            except CopyError as exc:
                result["track_error"] = str(exc)
        return result

    @app.post("/api/videos/{video_id}/browser-copy", status_code=202)
    async def prepare_browser_copy(video_id: CatalogId) -> dict[str, Any]:
        return await service.copies.prepare(await local_media(video_id))

    @app.post("/api/videos/{video_id}/browser-copy/cancel")
    async def cancel_browser_copy(video_id: CatalogId) -> dict[str, bool]:
        await service.copies.stop(video_id)
        return {"stopped": True}

    @app.get("/api/videos/{video_id}/browser-copy/stream")
    async def stream_browser_copy(video_id: CatalogId) -> FileResponse:
        source = await local_media(video_id)
        path = service.copies.ready_path(source)
        if path is None:
            raise HTTPException(404, "Browser copy is unavailable")
        return FileResponse(
            path, media_type="video/mp4",
            headers={"Cache-Control": "private, max-age=0, must-revalidate"},
        )

    @app.put("/api/videos/{video_id}/poster")
    def capture_poster(video_id: CatalogId, body: PosterRequest) -> dict[str, int]:
        video = database.get_video(video_id)
        if not video or video["status"] != "available":
            raise HTTPException(404, "Video unavailable")
        try:
            jpeg = service.poster_frame(video, body.position_ms)
            version = database.set_poster(video, jpeg, body.position_ms)
        except PreviewBusyError as exc:
            raise HTTPException(503, str(exc), headers={"Retry-After": "3"}) from exc
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (RuntimeError, ValueError, OSError) as exc:
            raise HTTPException(422, "Unable to capture this frame. Try another moment.") from exc
        return {"thumbnail_version": version}

    @app.delete("/api/videos/{video_id}/poster")
    def reset_poster(video_id: CatalogId) -> dict[str, int]:
        video = database.get_video(video_id)
        if not video or video["status"] != "available":
            raise HTTPException(404, "Video unavailable")
        try:
            version = database.set_poster(video, None) if video["poster_ms"] is not None else video["thumbnail_version"]
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"thumbnail_version": version}

    @app.get("/api/videos/{video_id}/thumbnail")
    def video_thumbnail(
        video_id: CatalogId,
        v: str | None = Query(default=None, max_length=100),
    ) -> Response:
        video = database.get_video(video_id)
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        resolve_started = time.perf_counter()
        poster = database.poster(video_id) if video["poster_ms"] is not None else None
        path = None if poster else service.resolve_thumbnail_path(video, automatic=True)
        resolve_ms = (time.perf_counter() - resolve_started) * 1000
        if path is None and not poster:
            raise HTTPException(status_code=404, detail="Local thumbnail not found")
        # Tabs that were open across an upgrade used updated_at as their cache key.
        # Redirect those ever-changing URLs to the stable thumbnail-only version so
        # they cannot repeatedly transfer the same image or occupy HTTP/1.1 slots.
        current = database.get_video(video_id) or video
        canonical_version = str(int(current.get("thumbnail_version") or 0))
        if v is not None and v != canonical_version:
            return RedirectResponse(
                url=f"/api/videos/{video_id}/thumbnail?v={canonical_version}",
                status_code=307,
                headers={"Cache-Control": derived_redirect_cache},
            )
        if poster:
            return Response(
                poster, media_type="image/jpeg",
                headers={"Cache-Control": derived_asset_cache, "X-Thumbnail-Storage": "catalog"},
            )
        media_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        return FileResponse(
            path,
            media_type=media_type,
            headers={
                "Cache-Control": derived_asset_cache,
                "X-Thumbnail-Storage": (
                    "ssd-cache" if service.is_thumbnail_cache_path(path) else "media-array"
                ),
                "Server-Timing": f"thumbnail-resolve;dur={resolve_ms:.1f}",
            },
        )

    @app.get("/api/videos/{video_id}/preview/{frame_index}")
    def video_preview_frame(
        video_id: CatalogId,
        frame_index: int,
        v: str | None = Query(default=None, max_length=100),
    ) -> Response:
        video = database.get_video(video_id)
        if not video or video.get("status") != "available":
            raise HTTPException(status_code=404, detail="Video is not available")
        if not 0 <= frame_index < service.PREVIEW_FRAME_COUNT:
            raise HTTPException(status_code=404, detail="Preview frame is out of range")
        try:
            canonical_version = service.preview_version(video)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if v != canonical_version:
            return RedirectResponse(
                url=(
                    f"/api/videos/{video_id}/preview/{frame_index}"
                    f"?v={canonical_version}"
                ),
                status_code=307,
                headers={"Cache-Control": derived_redirect_cache},
            )
        resolve_started = time.perf_counter()
        try:
            path = service.resolve_preview_frame(video, frame_index)
        except PreviewBusyError as exc:
            raise HTTPException(
                status_code=503,
                detail=str(exc),
                headers={"Retry-After": "3"},
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        resolve_ms = (time.perf_counter() - resolve_started) * 1000
        return FileResponse(
            path,
            media_type="image/jpeg",
            headers={
                "Cache-Control": derived_asset_cache,
                "X-Preview-Storage": "ssd-cache",
                "X-Preview-Frame": f"{frame_index + 1}/{service.PREVIEW_FRAME_COUNT}",
                "Server-Timing": f"preview-resolve;dur={resolve_ms:.1f}",
            },
        )

    @app.get("/api/videos/{video_id}/remote-thumbnail")
    async def remote_video_thumbnail(video_id: CatalogId) -> Response:
        video = await asyncio.to_thread(database.get_video, video_id)
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        existing = thumbnail_url(video)
        if existing:
            service.hydrate_remote_details_in_background(video)
            return RedirectResponse(url=existing, status_code=302)
        service.hydrate_remote_thumbnail_in_background(video)
        return Response(
            THUMBNAIL_PLACEHOLDER,
            media_type="image/svg+xml",
            headers={"Cache-Control": "no-store", "Retry-After": "5"},
        )

    @app.post("/api/videos/download-preview")
    def preview_inbox(body: Selection) -> list[dict[str, Any]]:
        return database.preview_downloads(body.video_ids, plugins.enabled_collection_ids)

    @app.post("/api/videos/bulk-download", status_code=202)
    def queue_inbox(body: Selection) -> dict[str, int]:
        try:
            count = database.queue_downloads(body.video_ids, plugins.enabled_collection_ids)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"queued": count, "already_active": len(set(body.video_ids)) - count}

    @app.post("/api/videos/{video_id}/download", status_code=202)
    def download_video(video_id: CatalogId) -> dict[str, str]:
        if not database.get_video(video_id):
            raise HTTPException(status_code=404, detail="Video not found")
        job_id = database.create_job(
            "download_video", video_id=video_id, message="Waiting to download", deduplicate=True
        )
        return {"job_id": job_id, "status": "queued"}

    def queue_video_repair(video_id: CatalogId, body: RepairRequest) -> dict[str, str]:
        video = database.get_video(video_id)
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
        if video.get("status") != "available" or not video.get("file_path"):
            raise HTTPException(status_code=409, detail="Only available videos can be repaired")
        job_id = database.create_job(
            "repair_video",
            video_id=video_id,
            payload={
                "duration_mode": body.duration_mode,
                "thumbnail_mode": body.thumbnail_mode,
            },
            message="Waiting to refresh media details",
            deduplicate=True,
        )
        return {"job_id": job_id, "status": "queued"}

    @app.post("/api/videos/{video_id}/thumbnail", status_code=202)
    def regenerate_video_thumbnail(video_id: CatalogId) -> dict[str, str]:
        return queue_video_repair(
            video_id,
            RepairRequest(duration_mode="missing", thumbnail_mode="regenerate"),
        )

    @app.post("/api/videos/{video_id}/metadata", status_code=202)
    def refresh_video_metadata(video_id: CatalogId) -> dict[str, str]:
        return queue_video_repair(
            video_id,
            RepairRequest(duration_mode="refresh", thumbnail_mode="none"),
        )

    @app.post("/api/videos/bulk-repair", status_code=202)
    def bulk_repair_videos(body: RepairRequest) -> dict[str, str]:
        if not body.video_ids:
            raise HTTPException(status_code=422, detail="Select at least one video")
        job_id = database.create_job(
            "repair_library",
            payload=body.model_dump(),
            message=f"Waiting to repair {len(body.video_ids)} selected videos",
        )
        return {"job_id": job_id, "status": "queued"}

    def selected_files(ids: list[int]) -> list[dict[str, Any]]:
        videos = database.available_videos_for_repair(list(dict.fromkeys(ids)))
        if {int(video["id"]) for video in videos} != set(ids):
            raise HTTPException(
                status_code=409,
                detail="One or more selected titles changed. Refresh the library and review again.",
            )
        return videos

    def deletion_preview(videos: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            return service.file_deletion_preview(videos)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/videos/delete-preview")
    def preview_video_deletion(body: DeleteVideosRequest) -> dict[str, Any]:
        return deletion_preview(selected_files(body.video_ids))

    @app.post("/api/videos/bulk-delete", status_code=202)
    def bulk_delete_videos(body: ConfirmVideoDeletion) -> dict[str, str]:
        videos = selected_files(body.video_ids)
        token = deletion_preview(videos)["review_token"]
        # Older API clients confirm the current selection on submission. The UI
        # includes a preview digest so a change while the dialog is open fails.
        if body.review_token is not None and body.review_token != token:
            raise HTTPException(409, "The files changed. Open the deletion preview again.")
        job_id = database.create_job(
            "delete_videos",
            payload={
                "video_ids": [video["id"] for video in videos],
                "review_token": token,
            },
            message=f"Waiting to delete {len(videos)} selected titles",
        )
        return {"job_id": job_id, "status": "queued"}

    @app.delete("/api/videos/{video_id}", status_code=202)
    def delete_video(video_id: CatalogId) -> dict[str, str]:
        if not database.get_video(video_id):
            raise HTTPException(status_code=404, detail="Video not found")
        return bulk_delete_videos(ConfirmVideoDeletion(video_ids=[video_id]))

    @app.get("/api/jobs")
    def list_jobs(
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0, le=MAX_DATABASE_INTEGER)] = 0,
        paginated: bool = Query(default=False),
        kind: str = Query(
            default="",
            pattern="^(|discover_url|sync_source|download_video|scan_library|import_ytdl_sub|repair_video|repair_library|delete_videos)$",
        ),
        exclude_kind: str = Query(
            default="",
            pattern="^(|discover_url|sync_source|download_video|scan_library|import_ytdl_sub|repair_video|repair_library|delete_videos)$",
        ),
        active_first: bool = Query(default=False),
        q: str = Query(default="", max_length=200),
        status: Literal["", "queued", "running", "completed", "failed", "cancelled", "active"] = "",
    ) -> Any:
        filters = {"kind": kind, "exclude_kind": exclude_kind}
        items = database.list_jobs(
            limit=limit,
            offset=offset,
            active_first=active_first,
            status=status,
            query=q,
            include_payload=False,
            **filters,
        )
        public_items = [_public_job(item) for item in items]
        if not paginated:
            return public_items
        return {
            "items": public_items,
            "total": database.count_jobs(status=status, query=q, **filters),
            "status_counts": database.job_status_counts(**filters),
            "limit": limit,
            "offset": offset,
        }

    @app.post("/api/library/scan", status_code=202)
    def scan_library() -> dict[str, str]:
        job_id = database.create_job(
            "scan_library", message="Waiting to scan existing library", deduplicate=True
        )
        return {"job_id": job_id, "status": "queued"}

    @app.post("/api/library/repair", status_code=202)
    def repair_library(body: RepairRequest) -> dict[str, str]:
        job_id = database.create_job(
            "repair_library",
            payload=body.model_dump(),
            message="Waiting to repair library metadata",
            deduplicate=not body.video_ids,
        )
        return {"job_id": job_id, "status": "queued"}

    @app.get("/api/library/cleanup-preview")
    async def cleanup_preview(
        max_duration_seconds: float = Query(default=30, gt=0, le=3600),
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            service.preview_short_videos, max_duration_seconds
        )

    @app.post("/api/library/cleanup-short", status_code=202)
    def cleanup_short_videos(body: ShortCleanupRequest) -> dict[str, str]:
        # Freeze the exact candidates at confirmation time. A count mismatch forces
        # the user to review again instead of deleting a changed set by accident.
        candidates = database.short_video_candidates(body.max_duration_seconds)
        if len(candidates) != body.expected_count:
            raise HTTPException(
                status_code=409,
                detail="The matching video set changed. Review the cleanup preview again.",
            )
        review_context = {"max_duration_seconds": body.max_duration_seconds}
        if service.review_deletion_token(candidates, context=review_context) != body.review_token:
            raise HTTPException(
                status_code=409,
                detail="The matching video files changed. Review the cleanup preview again.",
            )
        job_id = database.create_job(
            "delete_videos",
            payload={
                "video_ids": [int(video["id"]) for video in candidates],
                "review_token": body.review_token,
                "review_context": review_context,
            },
            message=f"Waiting to delete {len(candidates)} reviewed short videos",
        )
        return {"job_id": job_id, "status": "queued"}

    def import_text(body: ImportRequest) -> str:
        if body.yaml_text and body.server_path:
            raise HTTPException(status_code=422, detail="Provide YAML text or a server path, not both")
        if body.yaml_text:
            return body.yaml_text
        if body.server_path:
            try:
                return read_import_file(body.server_path, app_config.import_root)
            except (OSError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail="Paste ytdl-sub YAML or provide a server path")

    @app.post("/api/import/ytdl-sub/preview")
    def preview_import(body: ImportRequest) -> dict[str, Any]:
        try:
            candidates = parse_ytdl_sub_yaml(
                import_text(body), subscriptions=app_config.source_profiles.subscriptions
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"count": len(candidates), "candidates": [item.as_dict() for item in candidates]}

    @app.post("/api/import/ytdl-sub", status_code=202)
    def import_ytdl_sub(body: ImportRequest) -> dict[str, Any]:
        text = import_text(body)
        try:
            candidates = parse_ytdl_sub_yaml(
                text, subscriptions=app_config.source_profiles.subscriptions
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not candidates:
            raise HTTPException(status_code=422, detail="No media source URLs were found in this YAML")
        job_id = database.create_job(
            "import_ytdl_sub",
            payload={"yaml_text": text, "auto_download": body.auto_download},
            message=f"Waiting to import {len(candidates)} sources",
            deduplicate=True,
        )
        return {"job_id": job_id, "status": "queued", "count": len(candidates)}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        settings = database.get_settings()
        return {
            "download_format": settings.get(
                "download_format",
                "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            ),
            "write_subtitles": settings.get("write_subtitles", "false").lower() == "true",
            "sync_interval_hours": float(settings.get("sync_interval_hours", "6")),
        }

    @app.put("/api/settings")
    def update_settings(body: SettingsRequest) -> dict[str, Any]:
        database.update_settings(
            {
                "download_format": body.download_format,
                "write_subtitles": str(body.write_subtitles).lower(),
                "sync_interval_hours": str(body.sync_interval_hours),
            }
        )
        return get_settings()

    @app.get("/")
    def index() -> HTMLResponse:
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

    @app.get("/{path:path}")
    def spa_fallback(request: Request, path: str) -> HTMLResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

    return app


def run() -> None:
    uvicorn.run(
        "dwnshelf.main:create_app", host="127.0.0.1", port=8080, reload=False, factory=True
    )


if __name__ == "__main__":
    run()
