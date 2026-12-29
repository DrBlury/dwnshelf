from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .episodes import detect_episode, episode
from .formats import FORMAT_GROUPS, format_expression
from .media_tags import save_album

PLAYBACK_COLUMNS = (
    "p.position_seconds, p.playback_duration, COALESCE(p.watched, 0) AS watched, "
    "p.last_played_at, w.saved_at, substr(n.synopsis, 1, 240) AS summary"
)
PLAYBACK_JOIN = "JOIN playback p ON p.viewer=? AND p.video_id=v.id"
WATCH_LATER_JOIN = "JOIN watch_later w ON w.viewer=? AND w.video_id=v.id"


def _viewer_joins(watch_state: str = "", watch_later: bool = False, *, count: bool = False) -> str:
    """Let SQLite start with the viewer's index when a matching row is required."""
    joins = []
    if watch_state or not count:
        joins.append(("" if watch_state and watch_state != "unplayed" else "LEFT ") + PLAYBACK_JOIN)
    if watch_later or not count:
        joins.append(("" if watch_later else "LEFT ") + WATCH_LATER_JOIN)
    if not count:
        joins.append("LEFT JOIN video_notes n ON n.video_id=v.id")
    return " ".join(joins)


VIEWER_JOINS = _viewer_joins()

# The report and the matching Library filters deliberately use the same predicates.
CURATION_FILTERS = {
    "unfiled": "NOT EXISTS (SELECT 1 FROM collection_videos WHERE video_id=v.id)",
    "untagged": (
        "NOT EXISTS (SELECT 1 FROM video_labels WHERE video_id=v.id) AND "
        "NOT EXISTS (SELECT 1 FROM imported_video_tags WHERE video_id=v.id)"
    ),
    "missing_cover": (
        "COALESCE(v.thumbnail_path, '')='' AND "
        "NOT EXISTS (SELECT 1 FROM video_posters WHERE video_id=v.id) AND "
        "NOT EXISTS (SELECT 1 FROM media_inspections WHERE video_id=v.id AND art_index IS NOT NULL)"
    ),
    "missing_length": "COALESCE(v.duration_seconds, 0)<=0",
    "missing_summary": (
        "NOT EXISTS (SELECT 1 FROM video_notes WHERE video_id=v.id AND synopsis!='')"
    ),
}

VIDEO_UPLOAD_DATE_SQL = (
    "CASE WHEN length({prefix}upload_date)=8 THEN "
    "substr({prefix}upload_date,1,4)||'-'||substr({prefix}upload_date,5,2)||'-'||"
    "substr({prefix}upload_date,7,2) ELSE "
    "COALESCE({prefix}upload_date,{prefix}discovered_at) END"
)


def finite_duration(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (ValueError, OverflowError):
        return None


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def slugify(value: str, fallback: str = "unknown-creator") -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")
    return (slug[:100] or fallback).strip(".-")


def normalized_title(value: str) -> str:
    value = re.sub(r"\[[A-Za-z0-9_-]{6,}\]\s*$", "", value)
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", "", normalized)


def content_key(creator_name: str | None, title: str) -> str:
    return f"{slugify(creator_name or 'unknown-creator')}:{normalized_title(title)}"


def deletion_review_token(
    videos: list[dict[str, Any]],
    *,
    context: dict[str, Any] | None = None,
) -> str:
    """Digest the filesystem-relevant state frozen by a deletion confirmation."""

    payload = json.dumps(
        {
            "context": context or {},
            "videos": [
                [
                    int(video["id"]),
                    str(video.get("status") or ""),
                    str(video.get("display_title") or video.get("title") or ""),
                    video.get("creator_id"),
                    str(video.get("file_path") or ""),
                    int(video.get("file_size_bytes") or 0),
                    str(video.get("thumbnail_path") or ""),
                    video.get("duration_seconds"),
                    video.get("_review_files") or [],
                ]
                for video in sorted(videos, key=lambda item: int(item["id"]))
            ],
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SourceDeletedError(RuntimeError):
    """Raised when work tries to update a source that was deleted concurrently."""


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(schema)
            creator_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(creators)").fetchall()
            }
            if "directory_name" not in creator_columns:
                connection.execute("ALTER TABLE creators ADD COLUMN directory_name TEXT")
            if "excluded" not in creator_columns:
                connection.execute(
                    "ALTER TABLE creators ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0 "
                    "CHECK (excluded IN (0, 1))"
                )
            video_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(videos)").fetchall()
            }
            if "display_title" not in video_columns:
                # All existing overrides are null. Retain the index and replace only
                # its writers so the first edit is searchable on upgraded catalogs.
                connection.execute("ALTER TABLE videos ADD COLUMN display_title TEXT")
                connection.execute("DROP TRIGGER IF EXISTS videos_search_insert")
                connection.execute("DROP TRIGGER IF EXISTS videos_search_update")
            if "thumbnail_path" not in video_columns:
                connection.execute("ALTER TABLE videos ADD COLUMN thumbnail_path TEXT")
            if "file_size_bytes" not in video_columns:
                connection.execute("ALTER TABLE videos ADD COLUMN file_size_bytes INTEGER")
            if "thumbnail_version" not in video_columns:
                connection.execute(
                    "ALTER TABLE videos ADD COLUMN thumbnail_version INTEGER NOT NULL DEFAULT 0"
                )
                connection.execute(
                    "UPDATE videos SET thumbnail_version=1 WHERE thumbnail_path IS NOT NULL"
                )
            if "favorite" not in video_columns:
                connection.execute(
                    "ALTER TABLE videos ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0 "
                    "CHECK (favorite IN (0, 1))"
                )
            if "favorited_at" not in video_columns:
                connection.execute("ALTER TABLE videos ADD COLUMN favorited_at TEXT")
            self._migrate_source_categories(connection)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_sources_category "
                "ON sources(category, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_sources_plugin "
                "ON sources(plugin_id, created_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_favorite "
                "ON videos(favorite, favorited_at)"
            )
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (2)")
            migrated_jobs = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=3"
            ).fetchone()
            if migrated_jobs is None:
                connection.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE jobs_v3 (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL CHECK (
                            kind IN (
                                'discover_url', 'sync_source', 'download_video', 'scan_library',
                                'import_ytdl_sub', 'repair_video', 'repair_library', 'delete_videos'
                            )
                        ),
                        status TEXT NOT NULL DEFAULT 'queued' CHECK (
                            status IN ('queued', 'running', 'completed', 'failed', 'cancelled')
                        ),
                        source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
                        video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        progress REAL NOT NULL DEFAULT 0,
                        message TEXT NOT NULL DEFAULT '',
                        error TEXT,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        started_at TEXT,
                        finished_at TEXT
                    );
                    INSERT INTO jobs_v3 SELECT * FROM jobs;
                    DROP TABLE jobs;
                    ALTER TABLE jobs_v3 RENAME TO jobs;
                    CREATE INDEX idx_jobs_queue ON jobs(status, created_at);
                    INSERT INTO schema_migrations(version) VALUES (3);
                    COMMIT;
                    """
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_duration ON videos(status, duration_seconds)"
            )
            if connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=13"
            ).fetchone() is None:
                connection.execute("DROP INDEX IF EXISTS idx_videos_status_newest")
                connection.execute(
                    """UPDATE videos SET duration_seconds=NULL
                    WHERE duration_seconds IS NOT NULL AND (
                        typeof(duration_seconds) NOT IN ('real', 'integer')
                        OR duration_seconds < 0 OR duration_seconds > 1.7976931348623157e308
                    )"""
                )
                connection.execute("INSERT INTO schema_migrations(version) VALUES (13)")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_status_newest "
                f"ON videos(status, ({VIDEO_UPLOAD_DATE_SQL.format(prefix='')}) DESC, id DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_status_recently_added "
                "ON videos(status, COALESCE(downloaded_at, discovered_at) DESC, id DESC)"
            )
            connection.execute(
                """INSERT OR IGNORE INTO settings(key, value) VALUES (
                'download_format',
                'bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best'
                )"""
            )
            connection.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES ('write_subtitles', 'false')"
            )
            connection.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES ('sync_interval_hours', '6')"
            )
            migrated_creator_accounts = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=4"
            ).fetchone()
            if migrated_creator_accounts is None:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO creator_accounts(
                        creator_id, extractor, external_id, name, thumbnail_url, is_primary
                    )
                    SELECT id, extractor, external_id, name, thumbnail_url, 1 FROM creators
                    """
                )
                connection.execute("INSERT INTO schema_migrations(version) VALUES (4)")
            migrated_flat_entries = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=5"
            ).fetchone()
            if migrated_flat_entries is None:
                self._migrate_flat_entries(connection)
                connection.execute("INSERT INTO schema_migrations(version) VALUES (5)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (6)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (7)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (8)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (9)")
            migrated_video_search = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=10"
            ).fetchone()
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS video_search "
                "USING fts5(title, creator_name, media_id, tokenize='trigram')"
            )
            if migrated_video_search is None:
                connection.execute("DELETE FROM video_search")
                connection.execute(
                    """INSERT INTO video_search(rowid, title, creator_name, media_id)
                    SELECT v.id, v.title || COALESCE(char(10) || v.display_title, ''),
                           COALESCE(c.name, ''), COALESCE(v.media_id, '')
                    FROM videos v LEFT JOIN creators c ON c.id=v.creator_id"""
                )
                connection.execute(
                    "INSERT INTO schema_migrations(version) VALUES (10)"
                )
            connection.executescript(
                """
                CREATE TRIGGER IF NOT EXISTS videos_search_insert AFTER INSERT ON videos BEGIN
                    INSERT INTO video_search(rowid, title, creator_name, media_id)
                    VALUES (
                        NEW.id,
                        NEW.title || COALESCE(char(10) || NEW.display_title, ''),
                        COALESCE((SELECT name FROM creators WHERE id=NEW.creator_id), ''),
                        COALESCE(NEW.media_id, '')
                    );
                END;
                CREATE TRIGGER IF NOT EXISTS videos_search_update
                AFTER UPDATE OF title, display_title, media_id, creator_id ON videos
                WHEN NEW.title IS NOT OLD.title
                  OR NEW.display_title IS NOT OLD.display_title
                  OR NEW.media_id IS NOT OLD.media_id
                  OR NEW.creator_id IS NOT OLD.creator_id
                BEGIN
                    DELETE FROM video_search WHERE rowid=OLD.id;
                    INSERT INTO video_search(rowid, title, creator_name, media_id)
                    VALUES (
                        NEW.id,
                        NEW.title || COALESCE(char(10) || NEW.display_title, ''),
                        COALESCE((SELECT name FROM creators WHERE id=NEW.creator_id), ''),
                        COALESCE(NEW.media_id, '')
                    );
                END;
                CREATE TRIGGER IF NOT EXISTS videos_search_delete AFTER DELETE ON videos BEGIN
                    DELETE FROM video_search WHERE rowid=OLD.id;
                END;
                CREATE TRIGGER IF NOT EXISTS creators_search_rename
                AFTER UPDATE OF name ON creators
                WHEN NEW.name IS NOT OLD.name
                BEGIN
                    UPDATE video_search SET creator_name=NEW.name
                    WHERE rowid IN (SELECT id FROM videos WHERE creator_id=NEW.id);
                END;
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_history "
                "ON jobs(status, finished_at DESC, id)"
            )
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (12)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (14)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (15)")
            if not connection.execute(
                "SELECT 1 FROM schema_migrations WHERE version=16"
            ).fetchone():
                connection.execute(
                    """INSERT OR IGNORE INTO imported_video_tags(video_id, name, status)
                    SELECT v.id, trim(tag.value), v.status FROM videos v JOIN json_each(
                        CASE WHEN json_valid(v.raw_metadata_json) THEN v.raw_metadata_json END,
                        '$.tags'
                    ) AS tag WHERE tag.type='text' AND length(trim(tag.value)) BETWEEN 1 AND 100"""
                )
                connection.execute("DROP INDEX IF EXISTS idx_videos_creator")
                columns = {row["name"] for row in connection.execute(
                    "PRAGMA table_info(collection_videos)"
                )}
                if "position" not in columns:
                    connection.execute(
                        "ALTER TABLE collection_videos ADD COLUMN position INTEGER NOT NULL DEFAULT 0"
                    )
                    # Preserve the old cover order for existing collections.
                    connection.execute("UPDATE collection_videos SET position=-video_id")
                connection.execute("INSERT INTO schema_migrations(version) VALUES (16)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (17)")
            if "media_format" not in {
                row["name"] for row in connection.execute("PRAGMA table_xinfo(videos)")
            }:
                connection.execute(
                    "ALTER TABLE videos ADD COLUMN media_format TEXT "
                    f"GENERATED ALWAYS AS ({format_expression()}) VIRTUAL"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_format "
                "ON videos(media_format, status, COALESCE(downloaded_at, discovered_at) DESC, id DESC)"
            )
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (18)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (19)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (20)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (21)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (23)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (24)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (25)")
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES (26)")
            if "description" not in {
                row["name"] for row in connection.execute("PRAGMA table_info(collections)")
            }:
                connection.execute("ALTER TABLE collections ADD COLUMN description TEXT NOT NULL DEFAULT ''")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_collection_order "
                "ON collection_videos(collection_id, position, video_id)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_title "
                "ON videos(status, COALESCE(display_title, title) COLLATE NOCASE, id)"
            )

    @staticmethod
    def _migrate_source_categories(connection: sqlite3.Connection) -> None:
        """Upgrade the inline category constraint without recreating source IDs."""
        if connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version=22"
        ).fetchone():
            return
        connection.execute("SAVEPOINT source_categories")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(sources)")}
        definition = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='sources'"
        ).fetchone()["sql"]
        previous = "category" in columns and "'collection'" not in definition.casefold()
        if previous:
            connection.execute("DROP INDEX IF EXISTS idx_sources_category")
            connection.execute("ALTER TABLE sources RENAME COLUMN category TO previous_category")
        if previous or "category" not in columns:
            connection.execute(
                "ALTER TABLE sources ADD COLUMN category TEXT NOT NULL DEFAULT 'standard' "
                "CHECK (category IN ('standard', 'collection'))"
            )
        if previous:
            connection.execute(
                "UPDATE sources SET category='collection' WHERE previous_category!='standard'"
            )
            connection.execute("ALTER TABLE sources DROP COLUMN previous_category")
        if "plugin_id" not in columns:
            connection.execute("ALTER TABLE sources ADD COLUMN plugin_id TEXT")
        connection.execute(
            "UPDATE sources SET plugin_id='extended-sources' "
            "WHERE category='collection' AND plugin_id IS NULL"
        )
        connection.execute(
            """UPDATE jobs SET payload_json=json_set(
                payload_json, '$.category', 'collection',
                '$.plugin_id', COALESCE(json_extract(payload_json, '$.plugin_id'), 'extended-sources')
            ) WHERE kind='discover_url' AND status IN ('queued', 'running', 'failed')
              AND CASE WHEN json_valid(payload_json) THEN
                  json_extract(payload_json, '$.category') NOT IN ('standard', 'collection')
              END"""
        )
        connection.execute("INSERT INTO schema_migrations(version) VALUES (22)")
        connection.execute("RELEASE source_categories")

    def _migrate_flat_entries(self, connection: sqlite3.Connection) -> None:
        """Recover the provider and ID of flat entries from their original metadata."""
        rows = connection.execute(
            """
            SELECT id, source_url, status, lower(trim(json_extract(raw_metadata_json, '$.ie_key'))) AS provider
            FROM videos
            WHERE status!='ignored' AND instr(source_url, 'viewkey=') > 0
              AND CASE WHEN json_valid(raw_metadata_json) THEN
                  json_type(raw_metadata_json, '$.ie_key')='text'
                  AND lower(extractor)!=lower(trim(json_extract(raw_metadata_json, '$.ie_key')))
              END
            """
        ).fetchall()
        for row in rows:
            provider = row["provider"]
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", provider):
                continue
            source_url = str(row["source_url"] or "")
            try:
                viewkey = parse_qs(urlparse(source_url).query).get("viewkey", [None])[-1]
            except ValueError:
                continue
            if not viewkey:
                continue
            video_id = int(row["id"])
            target = connection.execute(
                """
                SELECT id, status FROM videos
                WHERE extractor=? AND media_id=? AND id!=?
                ORDER BY status='available' DESC, id
                LIMIT 1
                """,
                (provider, str(viewkey), video_id),
            ).fetchone()
            if target is None:
                connection.execute(
                    "UPDATE videos SET extractor=?, media_id=? WHERE id=?",
                    (provider, str(viewkey), video_id),
                )
                continue

            # If ingestion overwrote an available scanner record in place, keep that
            # record (and its file path) and fold a catalog-only canonical row into it.
            current_is_available = str(row["status"]) == "available"
            target_is_available = str(target["status"]) == "available"
            if current_is_available and target_is_available:
                # Two real files claim the same remote ID.  Preserve both records rather
                # than silently orphaning one; a later operator merge can review it.
                continue
            if current_is_available:
                kept_id, removed_id = video_id, int(target["id"])
            else:
                kept_id, removed_id = int(target["id"]), video_id
            connection.execute(
                """
                INSERT OR IGNORE INTO source_videos(source_id, video_id, position, added_at)
                SELECT source_id, ?, position, added_at FROM source_videos WHERE video_id=?
                """,
                (kept_id, removed_id),
            )
            connection.execute(
                "UPDATE jobs SET video_id=? WHERE video_id=?",
                (kept_id, removed_id),
            )
            connection.execute("DELETE FROM source_videos WHERE video_id=?", (removed_id,))
            connection.execute("DELETE FROM videos WHERE id=?", (removed_id,))
            if kept_id == video_id:
                connection.execute(
                    "UPDATE videos SET extractor=?, media_id=? WHERE id=?",
                    (provider, str(viewkey), kept_id),
                )

        # Imported names may differ from sidecars. Use available files to recover
        # the creator identity after repairing memberships.
        imported_channels = connection.execute(
            """
            SELECT s.id, s.creator_id
            FROM sources s JOIN creators c ON c.id=s.creator_id
            WHERE s.kind='channel' AND c.extractor='imported'
            """
        ).fetchall()
        for source in imported_channels:
            source_id = int(source["id"])
            old_creator_id = int(source["creator_id"])
            dominant = connection.execute(
                """
                SELECT v.creator_id,
                       SUM(CASE WHEN v.status='available' THEN 1 ELSE 0 END) AS available_count,
                       COUNT(*) AS video_count
                FROM source_videos sv JOIN videos v ON v.id=sv.video_id
                WHERE sv.source_id=? AND v.creator_id IS NOT NULL
                GROUP BY v.creator_id
                ORDER BY available_count DESC, video_count DESC, v.creator_id
                LIMIT 1
                """,
                (source_id,),
            ).fetchone()
            if (
                dominant is None
                or int(dominant["available_count"] or 0) == 0
                or int(dominant["creator_id"]) == old_creator_id
            ):
                continue
            target_creator_id = int(dominant["creator_id"])
            target_creator = connection.execute(
                "SELECT name FROM creators WHERE id=?", (target_creator_id,)
            ).fetchone()
            assert target_creator is not None
            connection.execute(
                "UPDATE sources SET creator_id=? WHERE id=?",
                (target_creator_id, source_id),
            )
            videos_to_move = connection.execute(
                """
                SELECT v.id, v.title FROM videos v
                JOIN source_videos sv ON sv.video_id=v.id
                WHERE sv.source_id=? AND v.creator_id=?
                """,
                (source_id, old_creator_id),
            ).fetchall()
            connection.executemany(
                "UPDATE videos SET creator_id=?, content_key=? WHERE id=?",
                [
                    (
                        target_creator_id,
                        content_key(str(target_creator["name"]), str(video["title"])),
                        int(video["id"]),
                    )
                    for video in videos_to_move
                ],
            )

        connection.execute(
            """
            DELETE FROM creators
            WHERE excluded=0
              AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.creator_id=creators.id)
              AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.creator_id=creators.id)
            """
        )

    def recover_interrupted_jobs(self) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = 'queued', started_at = NULL,
                    message = 'Recovered after service restart'
                WHERE status = 'running'
                """
            )
            connection.execute(
                "UPDATE videos SET status = 'queued' WHERE status = 'downloading'"
            )

    def prune_finished_jobs(self, *, retain_days: int, retain_limit: int) -> int:
        """Bound terminal job history without touching queued or running work."""

        with self.connect() as connection:
            expired = connection.execute(
                """DELETE FROM jobs
                WHERE status IN ('completed', 'failed', 'cancelled')
                  AND finished_at IS NOT NULL
                  AND julianday(finished_at) < julianday('now', ?)""",
                (f"-{retain_days} days",),
            ).rowcount
            overflow = connection.execute(
                """DELETE FROM jobs WHERE id IN (
                    SELECT id FROM jobs
                    WHERE status IN ('completed', 'failed', 'cancelled')
                    ORDER BY COALESCE(finished_at, created_at) DESC, rowid DESC
                    LIMIT -1 OFFSET ?
                )""",
                (retain_limit,),
            ).rowcount
        return int(expired + overflow)

    @staticmethod
    def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def get_settings(self) -> dict[str, str]:
        with self.connect() as connection:
            rows = connection.execute("SELECT key, value FROM settings ORDER BY key").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def update_settings(self, values: dict[str, str]) -> dict[str, str]:
        now = utc_now()
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                [(key, str(value), now) for key, value in values.items()],
            )
        return self.get_settings()

    def _upsert_creator_on_connection(
        self,
        connection: sqlite3.Connection,
        *,
        name: str,
        extractor: str,
        external_id: str | None,
        thumbnail_url: str | None,
        directory_name: str | None,
    ) -> int:
        clean_name = name.strip() or "Unknown creator"
        clean_extractor = extractor.strip() or "unknown"
        clean_external_id = external_id.strip() if external_id and external_id.strip() else None
        base_slug = slugify(clean_name)
        now = utc_now()

        if clean_external_id:
            account = connection.execute(
                """
                SELECT ca.creator_id, ca.is_primary
                FROM creator_accounts ca
                WHERE ca.extractor=? AND ca.external_id=?
                """,
                (clean_extractor, clean_external_id),
            ).fetchone()
            if account:
                creator_id = int(account["creator_id"])
                connection.execute(
                    """UPDATE creator_accounts
                    SET name=?, thumbnail_url=COALESCE(?, thumbnail_url), updated_at=?
                    WHERE extractor=? AND external_id=?""",
                    (clean_name, thumbnail_url, now, clean_extractor, clean_external_id),
                )
                if account["is_primary"]:
                    connection.execute(
                        """UPDATE creators
                        SET extractor=?, external_id=?, name=?,
                            thumbnail_url=COALESCE(?, thumbnail_url),
                            directory_name=COALESCE(?, directory_name), updated_at=?
                        WHERE id=?""",
                        (
                            clean_extractor, clean_external_id, clean_name, thumbnail_url,
                            directory_name, now, creator_id,
                        ),
                    )
                    videos = connection.execute(
                        "SELECT id, title FROM videos WHERE creator_id=?", (creator_id,)
                    ).fetchall()
                    connection.executemany(
                        "UPDATE videos SET content_key=? WHERE id=?",
                        [(content_key(clean_name, str(video["title"])), video["id"])
                         for video in videos],
                    )
                elif directory_name:
                    connection.execute(
                        """UPDATE creators SET directory_name=COALESCE(directory_name, ?),
                        updated_at=? WHERE id=?""",
                        (directory_name, now, creator_id),
                    )
                return creator_id

        row = connection.execute(
            """
            SELECT DISTINCT c.id
            FROM creators c
            LEFT JOIN creator_accounts ca ON ca.creator_id=c.id
            WHERE (c.name=? COLLATE NOCASE OR c.slug=? OR ca.name=? COLLATE NOCASE)
              AND (? IS NULL OR NOT EXISTS (
                SELECT 1 FROM creator_accounts other
                WHERE other.creator_id=c.id AND other.extractor=?
                  AND other.external_id IS NOT NULL AND other.external_id!=?
              ))
            ORDER BY (c.directory_name IS NOT NULL) DESC,
                CASE WHEN c.slug=? THEN 0 ELSE 1 END, c.id
            LIMIT 1
            """,
            (
                clean_name, slugify(clean_name, fallback=""), clean_name,
                clean_external_id, clean_extractor, clean_external_id, base_slug,
            ),
        ).fetchone()
        if row:
            creator_id = int(row["id"])
            has_accounts = connection.execute(
                "SELECT 1 FROM creator_accounts WHERE creator_id=? LIMIT 1", (creator_id,)
            ).fetchone()
            if clean_external_id:
                connection.execute(
                    """
                    INSERT INTO creator_accounts(
                        creator_id, extractor, external_id, name, thumbnail_url, is_primary
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        creator_id, clean_extractor, clean_external_id, clean_name,
                        thumbnail_url, int(has_accounts is None),
                    ),
                )
            else:
                account = connection.execute(
                    """SELECT 1 FROM creator_accounts
                    WHERE creator_id=? AND extractor=? AND external_id IS NULL
                      AND name=? COLLATE NOCASE""",
                    (creator_id, clean_extractor, clean_name),
                ).fetchone()
                if account is None:
                    connection.execute(
                        """
                        INSERT INTO creator_accounts(
                            creator_id, extractor, external_id, name, thumbnail_url, is_primary
                        ) VALUES (?, ?, NULL, ?, ?, ?)
                        """,
                        (
                            creator_id, clean_extractor, clean_name, thumbnail_url,
                            int(has_accounts is None),
                        ),
                    )
            if directory_name:
                connection.execute(
                    """UPDATE creators SET directory_name=COALESCE(directory_name, ?),
                    updated_at=? WHERE id=?""",
                    (directory_name, now, creator_id),
                )
            return creator_id

        candidate = base_slug
        suffix = 2
        while connection.execute("SELECT 1 FROM creators WHERE slug=?", (candidate,)).fetchone():
            candidate = f"{base_slug}-{suffix}"
            suffix += 1
        cursor = connection.execute(
            """
            INSERT INTO creators(extractor, external_id, name, slug, thumbnail_url, directory_name)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                clean_extractor, clean_external_id, clean_name, candidate,
                thumbnail_url, directory_name,
            ),
        )
        creator_id = int(cursor.lastrowid)
        connection.execute(
            """
            INSERT INTO creator_accounts(
                creator_id, extractor, external_id, name, thumbnail_url, is_primary
            ) VALUES (?, ?, ?, ?, ?, 1)
            """,
            (creator_id, clean_extractor, clean_external_id, clean_name, thumbnail_url),
        )
        return creator_id

    def upsert_creator(
        self,
        *,
        name: str,
        extractor: str = "generic",
        external_id: str | None = None,
        thumbnail_url: str | None = None,
        directory_name: str | None = None,
    ) -> int:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._upsert_creator_on_connection(
                connection,
                name=name,
                extractor=extractor,
                external_id=external_id,
                thumbnail_url=thumbnail_url,
                directory_name=directory_name,
            )

    def delete_orphan_creators(self) -> int:
        with self.connect() as connection:
            cursor = connection.execute(
                """DELETE FROM creators
                WHERE excluded=0
                  AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.creator_id=creators.id)
                  AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.creator_id=creators.id)"""
            )
            return cursor.rowcount

    def upsert_source(
        self,
        *,
        url: str,
        kind: str,
        title: str,
        creator_id: int | None,
        auto_download: bool,
        category: str = "standard",
        plugin_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        existing_source_id: int | None = None,
    ) -> int:
        if category not in {"standard", "collection"}:
            raise ValueError("Unsupported source category")
        now = utc_now()
        metadata_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self.connect() as connection:
            if existing_source_id is not None:
                cursor = connection.execute(
                    """
                    UPDATE sources SET url=?, kind=?, title=?, creator_id=?,
                        auto_download=?, category=?, plugin_id=?, status='active', metadata_json=?,
                        last_checked_at=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        url,
                        kind,
                        title,
                        creator_id,
                        int(auto_download),
                        category,
                        plugin_id,
                        metadata_json,
                        now,
                        now,
                        existing_source_id,
                    ),
                )
                if cursor.rowcount == 0:
                    raise SourceDeletedError("Source was deleted while it was refreshing")
                return existing_source_id
            connection.execute(
                """
                INSERT INTO sources(url, kind, title, creator_id, auto_download, category,
                                    plugin_id, metadata_json, last_checked_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    kind=excluded.kind, title=excluded.title,
                    creator_id=COALESCE(excluded.creator_id, sources.creator_id),
                    auto_download=excluded.auto_download,
                    category=excluded.category,
                    plugin_id=excluded.plugin_id,
                    status='active',
                    metadata_json=excluded.metadata_json,
                    last_checked_at=excluded.last_checked_at, updated_at=excluded.updated_at
                """,
                (
                    url,
                    kind,
                    title,
                    creator_id,
                    int(auto_download),
                    category,
                    plugin_id,
                    metadata_json,
                    now,
                    now,
                ),
            )
            row = connection.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()
            assert row is not None
            return int(row["id"])

    def upsert_video(
        self,
        *,
        extractor: str,
        media_id: str | None,
        source_url: str | None,
        title: str,
        creator_id: int | None,
        creator_name: str | None,
        upload_date: str | None = None,
        duration_seconds: float | None = None,
        description: str | None = None,
        thumbnail_url: str | None = None,
        thumbnail_path: str | None = None,
        file_path: str | None = None,
        file_size_bytes: int | None = None,
        metadata_path: str | None = None,
        status: str = "discovered",
        imported: bool = False,
        raw_metadata: dict[str, Any] | None = None,
    ) -> tuple[int, bool]:
        now = utc_now()
        duration_seconds = finite_duration(duration_seconds)
        raw_json = json.dumps(raw_metadata or {}, ensure_ascii=False)
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            resolved_creator_name = creator_name
            creator_excluded = False
            if creator_id is not None:
                creator = connection.execute(
                    "SELECT name, excluded FROM creators WHERE id=?", (creator_id,)
                ).fetchone()
                if creator is not None:
                    resolved_creator_name = str(creator["name"])
                    creator_excluded = bool(creator["excluded"])
            if creator_excluded:
                status = "ignored"
            key = content_key(resolved_creator_name, title)
            row = None
            if media_id:
                row = connection.execute(
                    "SELECT * FROM videos WHERE extractor=? AND media_id=?",
                    (extractor, media_id),
                ).fetchone()
            if row is None and file_path:
                row = connection.execute("SELECT * FROM videos WHERE file_path=?", (file_path,)).fetchone()
            if row is None and key.endswith(":") is False:
                if media_id:
                    row = connection.execute(
                        """SELECT * FROM videos
                        WHERE content_key=? AND creator_id IS ? AND media_id IS NULL
                          AND (? IS NULL OR file_path IS NULL OR file_path=?)
                        ORDER BY status='available' DESC LIMIT 1""",
                        (key, creator_id, file_path, file_path),
                    ).fetchone()
                else:
                    row = connection.execute(
                        """SELECT * FROM videos WHERE content_key=? AND creator_id IS ?
                          AND (? IS NULL OR file_path IS NULL OR file_path=?)
                        ORDER BY status='available' DESC LIMIT 1""",
                        (key, creator_id, file_path, file_path),
                    ).fetchone()

            if row is not None:
                old = dict(row)
                if not media_id and old["media_id"]:
                    extractor = str(old["extractor"])
                resolved_status = (
                    "ignored" if creator_excluded or old["status"] == "ignored"
                    else "available"
                    if old["status"] == "available" or status == "available"
                    else status if old["status"] in {"discovered", "failed"} else old["status"]
                )
                connection.execute(
                    """
                    UPDATE videos SET
                        extractor=?, media_id=COALESCE(?, media_id),
                        source_url=COALESCE(?, source_url), title=?,
                        creator_id=COALESCE(?, creator_id), upload_date=COALESCE(?, upload_date),
                        duration_seconds=COALESCE(?, duration_seconds),
                        description=COALESCE(?, description), thumbnail_url=COALESCE(?, thumbnail_url),
                        thumbnail_version=thumbnail_version +
                            CASE WHEN ? IS NOT NULL AND ? IS NOT thumbnail_path THEN 1 ELSE 0 END,
                        thumbnail_path=COALESCE(?, thumbnail_path),
                        file_path=COALESCE(?, file_path), file_size_bytes=COALESCE(?, file_size_bytes),
                        metadata_path=COALESCE(?, metadata_path),
                        content_key=?, status=?, imported=MAX(imported, ?),
                        raw_metadata_json=CASE WHEN ? != '{}' THEN
                            json_patch(raw_metadata_json, ?) ELSE raw_metadata_json END,
                        downloaded_at=CASE WHEN ?='available' THEN COALESCE(downloaded_at, ?) ELSE downloaded_at END,
                        updated_at=? WHERE id=?
                    """,
                    (
                        extractor, media_id, source_url, title, creator_id, upload_date,
                        duration_seconds, description, thumbnail_url, thumbnail_path, thumbnail_path,
                        thumbnail_path,
                        file_path, file_size_bytes, metadata_path,
                        key, resolved_status, int(imported), raw_json, raw_json,
                        resolved_status, now, now, old["id"],
                    ),
                )
                if resolved_status == "available" and raw_metadata and raw_metadata.get("album"):
                    save_album(connection, int(old["id"]), raw_metadata, resolved_creator_name)
                if resolved_status == "available" and (item := episode(raw_metadata or {}, title=title)):
                    detect_episode(connection, int(old["id"]), item)
                return int(old["id"]), False

            cursor = connection.execute(
                """
                INSERT INTO videos(
                    extractor, media_id, source_url, title, creator_id, upload_date,
                    duration_seconds, description, thumbnail_url, thumbnail_path,
                    thumbnail_version, file_path,
                    file_size_bytes, metadata_path, content_key, status, imported,
                    raw_metadata_json, downloaded_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    extractor, media_id, source_url, title, creator_id, upload_date,
                    duration_seconds, description, thumbnail_url, thumbnail_path,
                    1 if thumbnail_path else 0, file_path,
                    file_size_bytes, metadata_path,
                    key, status, int(imported), raw_json,
                    now if status == "available" else None, now,
                ),
            )
            if status == "available" and raw_metadata and raw_metadata.get("album"):
                save_album(connection, int(cursor.lastrowid), raw_metadata, resolved_creator_name)
            if status == "available" and (item := episode(raw_metadata or {}, title=title)):
                detect_episode(connection, int(cursor.lastrowid), item)
            return int(cursor.lastrowid), True

    def find_dominant_available_creator(
        self, media_keys: list[tuple[str, str | None]]
    ) -> dict[str, Any] | None:
        """Return the creator owning most available files matching remote media IDs."""
        ids_by_extractor: dict[str, set[str]] = defaultdict(set)
        for extractor, value in media_keys:
            if value:
                ids_by_extractor[extractor].add(value)
        counts: dict[int, int] = defaultdict(int)
        with self.connect() as connection:
            for extractor, media_ids in ids_by_extractor.items():
                values = sorted(media_ids)
                for start in range(0, len(values), 400):
                    chunk = values[start : start + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    matches = connection.execute(
                        f"""
                        SELECT creator_id, COUNT(*) AS match_count
                        FROM videos
                        WHERE status='available' AND creator_id IS NOT NULL
                          AND extractor=? AND media_id IN ({placeholders})
                        GROUP BY creator_id
                        """,
                        [extractor, *chunk],
                    ).fetchall()
                    for match in matches:
                        counts[int(match["creator_id"])] += int(match["match_count"])
            if not counts:
                return None
            creator_id = min(counts, key=lambda value: (-counts[value], value))
            creator = connection.execute(
                "SELECT * FROM creators WHERE id=?", (creator_id,)
            ).fetchone()
        return dict(creator) if creator is not None else None

    def cached_inspections(self, paths: list[str]) -> dict[str, tuple[str, str]]:
        """Look up one scanner batch without holding a connection across filesystem I/O."""
        with self.connect() as conn:
            return {
                path: (stamp, fields)
                for path, stamp, fields in conn.execute(
                    f"""SELECT v.file_path, i.signature, i.fields
                        FROM videos v JOIN media_inspections i ON i.video_id=v.id
                        WHERE v.file_path IN ({",".join("?" for _ in paths)})""",
                    paths,
                )
            }

    def index_media_batch(self, records: list[dict[str, Any]]) -> None:
        """Upsert scanner records in one transaction for network-backed SQLite paths."""
        if not records:
            return
        now = utc_now()
        creator_cache: dict[tuple[str, str | None, str], tuple[int, str, bool]] = {}
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for record in records:
                file_path = str(record["file_path"])
                row = connection.execute(
                    "SELECT * FROM videos WHERE file_path=?", (file_path,)
                ).fetchone()
                extractor = str(record["extractor"])
                if row is not None and record.get("identity_from_metadata") is False:
                    extractor = str(row["extractor"])
                external_id = record.get("creator_external_id")
                creator_name = str(record["creator_name"] or "Unknown creator")
                creator_cache_key = (extractor, external_id, creator_name.casefold())
                creator_identity = None
                if row is not None and (
                    record.get("creator_from_metadata") is False
                    or (record.get("embedded_artist") and row["source_url"])
                ):
                    creator_row = connection.execute(
                        "SELECT id, name, excluded FROM creators WHERE id=?", (row["creator_id"],)
                    ).fetchone()
                    if creator_row is not None:
                        creator_identity = (
                            int(creator_row["id"]), str(creator_row["name"]),
                            bool(creator_row["excluded"]),
                        )
                if creator_identity is None:
                    creator_identity = creator_cache.get(creator_cache_key)
                if creator_identity is None:
                    creator_id = self._upsert_creator_on_connection(
                        connection,
                        name=creator_name,
                        extractor=extractor,
                        external_id=external_id,
                        thumbnail_url=record.get("creator_thumbnail"),
                        directory_name=record.get("creator_directory"),
                    )
                    creator_row = connection.execute(
                        "SELECT name, excluded FROM creators WHERE id=?", (creator_id,)
                    ).fetchone()
                    assert creator_row is not None
                    creator_identity = (
                        creator_id, str(creator_row["name"]), bool(creator_row["excluded"])
                    )
                    creator_cache[creator_cache_key] = creator_identity
                creator_id, canonical_creator_name, creator_excluded = creator_identity
                if creator_excluded:
                    continue

                media_id = record.get("media_id")
                key = content_key(canonical_creator_name, str(record["title"]))
                if row is not None and record.get("identity_from_metadata") is False:
                    extractor = str(row["extractor"])
                    media_id = row["media_id"] or media_id
                if media_id:
                    identity_row = connection.execute(
                        "SELECT * FROM videos WHERE extractor=? AND media_id=?",
                        (extractor, media_id),
                    ).fetchone()
                    if identity_row is not None and (
                        row is None or row["id"] != identity_row["id"]
                    ):
                        if row is None and (
                            not identity_row["file_path"]
                            or not Path(identity_row["file_path"]).is_file()
                        ):
                            row = identity_row
                        else:
                            # Keep both real files, including alternate encodings of one
                            # remote video, without stealing the canonical media identity.
                            media_id = row["media_id"] if row is not None else None
                if row is None and not key.endswith(":"):
                    row = connection.execute(
                        """SELECT * FROM videos WHERE content_key=? AND creator_id=?
                          AND file_path IS NULL
                          AND (media_id IS NULL OR (? IS NULL AND extractor=?))
                        ORDER BY id LIMIT 1""",
                        (key, creator_id, media_id, extractor),
                    ).fetchone()
                raw_json = json.dumps(record.get("raw_metadata") or {}, ensure_ascii=False)
                if row is not None:
                    if row["status"] == "ignored":
                        continue
                    connection.execute(
                        """
                        UPDATE videos SET extractor=?, media_id=COALESCE(?, media_id),
                          source_url=COALESCE(?, source_url), title=?, creator_id=?,
                          upload_date=COALESCE(?, upload_date), duration_seconds=COALESCE(?, duration_seconds),
                          description=COALESCE(?, description), thumbnail_url=COALESCE(?, thumbnail_url),
                          thumbnail_version=thumbnail_version +
                            CASE WHEN ? IS NOT NULL AND ? IS NOT thumbnail_path THEN 1 ELSE 0 END,
                          thumbnail_path=COALESCE(?, thumbnail_path), file_path=?,
                          file_size_bytes=COALESCE(?, file_size_bytes),
                          metadata_path=COALESCE(?, metadata_path), content_key=?,
                          status='available', imported=1,
                          raw_metadata_json=json_patch(raw_metadata_json, ?),
                          downloaded_at=COALESCE(downloaded_at, ?), updated_at=? WHERE id=?
                        """,
                        (
                            extractor, media_id, record.get("source_url"), record["title"], creator_id,
                            record.get("upload_date"), record.get("duration_seconds"),
                            record.get("description"), record.get("thumbnail_url"),
                            record.get("thumbnail_path"), record.get("thumbnail_path"),
                            record.get("thumbnail_path"), file_path, record.get("file_size_bytes"),
                            record.get("metadata_path"), key, raw_json, now, now, row["id"],
                        ),
                    )
                    video_id = int(row["id"])
                else:
                    cursor = connection.execute(
                        """
                        INSERT INTO videos(
                          extractor, media_id, source_url, title, creator_id, upload_date,
                          duration_seconds, description, thumbnail_url, thumbnail_path,
                          thumbnail_version, file_path,
                          file_size_bytes, metadata_path, content_key, status, imported,
                          raw_metadata_json, downloaded_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'available', 1, ?, ?, ?)
                        """,
                        (
                            extractor, media_id, record.get("source_url"), record["title"], creator_id,
                            record.get("upload_date"), record.get("duration_seconds"),
                            record.get("description"), record.get("thumbnail_url"),
                            record.get("thumbnail_path"),
                            1 if record.get("thumbnail_path") else 0,
                            file_path, record.get("file_size_bytes"),
                            record.get("metadata_path"), key, raw_json, now, now,
                        ),
                    )
                    video_id = int(cursor.lastrowid)
                if "episode_info" in record:
                    detect_episode(connection, video_id, record["episode_info"])
                if "album_info" in record:
                    save_album(connection, video_id, record["album_info"], canonical_creator_name)
                if record.get("inspection"):
                    stamp, fields = record["inspection"]
                    current = connection.execute(
                        "SELECT signature, art_index FROM media_inspections WHERE video_id=?",
                        (video_id,),
                    ).fetchone()
                    if not current or current["signature"] != stamp:
                        connection.execute(
                            """INSERT OR REPLACE INTO media_inspections
                               (video_id, signature, fields, art_index) VALUES (?,?,?,?)""",
                            (video_id, stamp, json.dumps(fields), fields.get("art_index")),
                        )
                        if not record.get("thumbnail_path") or fields.get("art_index") is not None or (
                            current and current["art_index"] is not None
                        ):
                            connection.execute(
                                "UPDATE videos SET thumbnail_version=thumbnail_version+1 WHERE id=?",
                                (video_id,),
                            )

    def link_source_video(self, source_id: int, video_id: int, position: int | None) -> None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM sources WHERE id=?", (source_id,)
            ).fetchone() is None:
                raise SourceDeletedError("Source was deleted while it was refreshing")
            connection.execute(
                """
                INSERT INTO source_videos(source_id, video_id, position) VALUES (?, ?, ?)
                ON CONFLICT(source_id, video_id) DO UPDATE SET position=excluded.position
                """,
                (source_id, video_id, position),
            )

    def reconcile_source_videos(self, source_id: int, video_ids: list[int]) -> None:
        """Reconcile a complete source snapshot, including an empty source."""
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM sources WHERE id=?", (source_id,)
            ).fetchone() is None:
                raise SourceDeletedError("Source was deleted while it was refreshing")
            connection.execute("CREATE TEMP TABLE current_source_videos(id INTEGER PRIMARY KEY)")
            connection.executemany(
                "INSERT OR IGNORE INTO current_source_videos(id) VALUES (?)",
                ((video_id,) for video_id in video_ids),
            )
            connection.execute("CREATE TEMP TABLE stale_source_videos(id INTEGER PRIMARY KEY)")
            connection.execute(
                """INSERT INTO stale_source_videos(id)
                SELECT video_id FROM source_videos WHERE source_id=?
                  AND video_id NOT IN (SELECT id FROM current_source_videos)""",
                (source_id,),
            )
            connection.execute(
                """DELETE FROM source_videos WHERE source_id=?
                  AND video_id IN (SELECT id FROM stale_source_videos)""",
                (source_id,),
            )
            connection.execute(
                """DELETE FROM videos
                WHERE id IN (SELECT id FROM stale_source_videos)
                  AND status IN ('discovered', 'failed') AND file_path IS NULL
                  AND favorite=0
                  AND NOT EXISTS (
                    SELECT 1 FROM source_videos sv WHERE sv.video_id=videos.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM jobs j WHERE j.video_id=videos.id
                      AND j.status IN ('queued', 'running')
                  )"""
            )
            connection.execute(
                """
                DELETE FROM creators
                WHERE excluded=0
                  AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.creator_id=creators.id)
                  AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.creator_id=creators.id)
                """
            )

    def create_job(
        self,
        kind: str,
        *,
        source_id: int | None = None,
        video_id: int | None = None,
        payload: dict[str, Any] | None = None,
        message: str = "Queued",
        deduplicate: bool = False,
    ) -> str:
        payload_json = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"))
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if source_id is not None and connection.execute(
                "SELECT 1 FROM sources WHERE id=?", (source_id,)
            ).fetchone() is None:
                raise SourceDeletedError("Source no longer exists")
            if deduplicate:
                row = connection.execute(
                    """SELECT id FROM jobs WHERE kind=? AND COALESCE(source_id,-1)=COALESCE(?,-1)
                    AND COALESCE(video_id,-1)=COALESCE(?,-1) AND payload_json=?
                    AND status IN ('queued','running')
                    ORDER BY created_at LIMIT 1""",
                    (kind, source_id, video_id, payload_json),
                ).fetchone()
                if row:
                    return str(row["id"])
            job_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO jobs(id, kind, source_id, video_id, payload_json, message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, kind, source_id, video_id, payload_json, message),
            )
            if video_id and kind == "download_video":
                connection.execute(
                    "UPDATE videos SET status='queued', updated_at=? WHERE id=? AND status!='available'",
                    (utc_now(), video_id),
                )
            return job_id

    @staticmethod
    def _review_downloads(
        connection: sqlite3.Connection, video_ids: list[int], enabled_plugins: tuple[str, ...],
    ) -> tuple[list[dict[str, Any]], dict[int, int]]:
        """Resolve the same ordered selection for preview and for the final write."""
        ids = list(dict.fromkeys(video_ids))
        params = ",".join("?" for _ in ids)
        videos = {
            row["id"]: row for row in connection.execute(
                f"""SELECT v.id, COALESCE(v.display_title, v.title) AS title,
                    c.name AS creator_name, v.duration_seconds, v.status, v.source_url
                FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
                WHERE v.id IN ({params})""",
                ids,
            )
        }
        active = {
            row[0] for row in connection.execute(
                f"""SELECT video_id FROM jobs WHERE kind='download_video'
                AND status IN ('queued', 'running') AND video_id IN ({params})""",
                ids,
            )
        }
        # Prefer an ordinary source for cancellation and worker plugin checks.
        # A manually retained video may legitimately have no source membership.
        linked: set[int] = set()
        sources: dict[int, int] = {}
        for row in connection.execute(
            f"""SELECT sv.video_id, s.id, s.plugin_id FROM source_videos sv
            JOIN sources s ON sv.source_id=s.id WHERE sv.video_id IN ({params})
            ORDER BY s.plugin_id IS NOT NULL, s.id""",
            ids,
        ):
            linked.add(row["video_id"])
            if not row["plugin_id"] or row["plugin_id"] in enabled_plugins:
                sources.setdefault(row["video_id"], row["id"])

        items = []
        for key in ids:
            row = videos.get(key)
            if row is None:
                items.append({"id": key, "state": "missing"})
                continue
            if key in active:
                state = "active"
            elif row["status"] == "available":
                state = "downloaded"
            elif row["status"] not in {"discovered", "failed"} or not row["source_url"]:
                state = "unavailable"
            elif key in linked and key not in sources:
                state = "disabled"
            else:
                state = "ready"
            items.append({
                "id": key, "state": state, "title": row["title"],
                "creator_name": row["creator_name"], "duration_seconds": row["duration_seconds"],
            })
        return items, sources

    def preview_downloads(
        self, video_ids: list[int], enabled_plugins: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        with self.connect() as connection:
            connection.execute("BEGIN")
            items, _ = self._review_downloads(connection, video_ids, enabled_plugins)
            return items

    def queue_downloads(
        self, video_ids: list[int], enabled_plugins: tuple[str, ...],
    ) -> int:
        """Queue a reviewed inbox selection atomically, even across overlapping sources."""
        if not video_ids:
            return 0
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            items, sources = self._review_downloads(connection, video_ids, enabled_plugins)
            states = {item["state"] for item in items}
            if "missing" in states:
                raise LookupError("A selected video no longer exists. Refresh and try again.")
            if states - {"ready", "active", "disabled"}:
                raise ValueError("A selection is no longer downloadable. Refresh and try again.")
            if "disabled" in states:
                raise ValueError("A source plugin is disabled. Choose a different video.")
            pending = [item["id"] for item in items if item["state"] == "ready"]
            connection.executemany(
                """INSERT INTO jobs(id,kind,source_id,video_id,message)
                VALUES (?, 'download_video', ?, ?, 'Waiting to download')""",
                [(str(uuid.uuid4()), sources.get(key), key) for key in pending],
            )
            now = utc_now()
            connection.executemany(
                "UPDATE videos SET status='queued', updated_at=? WHERE id=?",
                [(now, key) for key in pending],
            )
        return len(pending)

    def claim_next_job(self) -> dict[str, Any] | None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM jobs WHERE status='queued'
                ORDER BY CASE kind
                    WHEN 'delete_videos' THEN 0
                    WHEN 'download_video' THEN 0
                    WHEN 'repair_video' THEN 1
                    WHEN 'repair_library' THEN 1
                    WHEN 'discover_url' THEN 1
                    WHEN 'import_ytdl_sub' THEN 1
                    WHEN 'scan_library' THEN 2
                    WHEN 'sync_source' THEN 3
                    ELSE 4
                END, created_at, rowid
                LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE jobs SET status='running', started_at=?, message='Starting' WHERE id=?",
                (utc_now(), row["id"]),
            )
            result = dict(row)
            result["status"] = "running"
            return result

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        progress: float | None = None,
        message: str | None = None,
        error: str | None = None,
    ) -> None:
        fields: list[str] = []
        values: list[Any] = []
        if status is not None:
            fields.append("status=?")
            values.append(status)
            if status in {"completed", "failed", "cancelled"}:
                fields.append("finished_at=?")
                values.append(utc_now())
        if progress is not None:
            fields.append("progress=?")
            values.append(max(0, min(progress, 1)))
        if message is not None:
            fields.append("message=?")
            values.append(message[:1000])
        if error is not None:
            fields.append("error=?")
            values.append(error[:8000])
        if not fields:
            return
        values.append(job_id)
        with self.connect() as connection:
            connection.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id=?", values)

    def get_source(self, source_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT s.*, c.name AS creator_name
                FROM sources s LEFT JOIN creators c ON c.id=s.creator_id
                WHERE s.id=?""",
                (source_id,),
            ).fetchone()
        return self._dict(row)

    def update_source(self, source_id: int, values: dict[str, bool]) -> dict[str, Any] | None:
        allowed = {"enabled", "auto_download"}
        fields = [key for key in values if key in allowed]
        if not fields:
            return self.get_source(source_id)
        assignments = ", ".join(f"{key}=?" for key in fields)
        parameters: list[Any] = [int(bool(values[key])) for key in fields]
        parameters.extend([utc_now(), source_id])
        with self.connect() as connection:
            connection.execute(
                f"UPDATE sources SET {assignments}, updated_at=? WHERE id=?", parameters
            )
        return self.get_source(source_id)

    def delete_source(self, source_id: int) -> dict[str, Any] | None:
        """Stop watching a source without deleting its catalogued or downloaded videos."""
        now = utc_now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            source = connection.execute(
                """
                SELECT s.*, c.name AS creator_name,
                    COUNT(sv.video_id) AS video_count,
                    SUM(CASE WHEN v.status='available' THEN 1 ELSE 0 END) AS available_count
                FROM sources s
                LEFT JOIN creators c ON c.id=s.creator_id
                LEFT JOIN source_videos sv ON sv.source_id=s.id
                LEFT JOIN videos v ON v.id=sv.video_id
                WHERE s.id=? GROUP BY s.id
                """,
                (source_id,),
            ).fetchone()
            if source is None:
                return None

            queued_downloads = connection.execute(
                """
                SELECT DISTINCT video_id FROM jobs
                WHERE source_id=? AND kind='download_video' AND status='queued'
                  AND video_id IS NOT NULL
                """,
                (source_id,),
            ).fetchall()
            jobs_cancelled = connection.execute(
                """
                UPDATE jobs SET status='cancelled', finished_at=?,
                    message='Cancelled because the source was deleted'
                WHERE source_id=? AND status='queued'
                """,
                (now, source_id),
            ).rowcount
            connection.execute("DELETE FROM sources WHERE id=?", (source_id,))

            reset_video_ids = [int(row["video_id"]) for row in queued_downloads]
            if reset_video_ids:
                placeholders = ",".join("?" for _ in reset_video_ids)
                connection.execute(
                    f"""
                    UPDATE videos SET status='discovered', updated_at=?
                    WHERE id IN ({placeholders}) AND status='queued'
                      AND NOT EXISTS (
                        SELECT 1 FROM jobs j WHERE j.video_id=videos.id
                          AND j.kind='download_video' AND j.status IN ('queued','running')
                      )
                    """,
                    [now, *reset_video_ids],
                )
            connection.execute(
                """
                DELETE FROM creators
                WHERE excluded=0
                  AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.creator_id=creators.id)
                  AND NOT EXISTS (SELECT 1 FROM videos v WHERE v.creator_id=creators.id)
                """
            )

        result = dict(source)
        result["video_count"] = int(result.get("video_count") or 0)
        result["available_count"] = int(result.get("available_count") or 0)
        result["jobs_cancelled"] = jobs_cancelled
        return result

    def mark_source_checked(self, source_id: int, status: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE sources SET status=?, last_checked_at=?, updated_at=? WHERE id=?",
                (status, utc_now(), utc_now(), source_id),
            )

    def due_sources(
        self,
        interval_hours: float,
        limit: int = 100,
        enabled_plugin_ids: tuple[str, ...] = (),
    ) -> list[int]:
        if interval_hours <= 0:
            return []
        modifier = f"-{interval_hours} hours"
        plugin_placeholders = ",".join("?" for _ in enabled_plugin_ids)
        plugin_filter = (
            f"(s.plugin_id IS NULL OR s.plugin_id IN ({plugin_placeholders}))"
            if enabled_plugin_ids
            else "s.plugin_id IS NULL"
        )
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT s.id FROM sources s
                WHERE s.enabled=1
                  AND {plugin_filter}
                  AND (s.last_checked_at IS NULL OR julianday(s.last_checked_at) <= julianday('now', ?))
                  AND NOT EXISTS (
                    SELECT 1 FROM jobs j WHERE j.source_id=s.id AND j.kind='sync_source'
                    AND j.status IN ('queued','running')
                  )
                ORDER BY COALESCE(s.last_checked_at, s.created_at) LIMIT ?
                """,
                [*enabled_plugin_ids, modifier, limit],
            ).fetchall()
        return [int(row["id"]) for row in rows]

    def get_video(self, video_id: int, *, viewer: str | None = None) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                f"""SELECT v.*, c.name AS creator_name, c.slug AS creator_slug,
                c.directory_name AS creator_directory, {PLAYBACK_COLUMNS},
                (SELECT position_ms FROM video_posters WHERE video_id=v.id) AS poster_ms,
                i.art_index, json_extract(i.fields,'$.kind') AS preview_kind
                FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
                LEFT JOIN media_inspections i ON i.video_id=v.id
                {VIEWER_JOINS} WHERE v.id=?""",
                (viewer, viewer, video_id),
            ).fetchone()
        return self._dict(row)

    def poster(self, video_id: int) -> bytes | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT jpeg FROM video_posters WHERE video_id=?", (video_id,)
            ).fetchone()
        return row[0] if row else None

    def set_poster(
        self, video: dict[str, Any], jpeg: bytes | None, position_ms: int = 0
    ) -> int:
        """Publish the new bytes and cache version together. No source artwork is replaced."""
        with self.connect() as connection:
            updated = connection.execute(
                """UPDATE videos SET thumbnail_version=thumbnail_version+1, updated_at=?
                WHERE id=? AND status='available' AND thumbnail_version=? AND file_path IS ?
                RETURNING thumbnail_version""",
                (utc_now(), video["id"], video["thumbnail_version"], video["file_path"]),
            ).fetchone()
            if not updated:
                raise LookupError("This video changed. Refresh and try again.")
            if jpeg is None:
                connection.execute("DELETE FROM video_posters WHERE video_id=?", (video["id"],))
            else:
                connection.execute(
                    """INSERT INTO video_posters(video_id, position_ms, jpeg) VALUES (?, ?, ?)
                       ON CONFLICT(video_id) DO UPDATE SET
                         position_ms=excluded.position_ms, jpeg=excluded.jpeg""",
                    (video["id"], position_ms, jpeg),
                )
        return updated[0]

    def track_preferences(self, viewer: str, video_id: int, scope: str) -> dict | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT settings FROM track_preferences WHERE video_id=? AND viewer=? AND scope=?",
                (video_id, viewer, scope),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save_track_preferences(
        self, viewer: str, video_id: int, scope: str, settings: dict
    ) -> bool:
        with self.connect() as connection:
            return bool(connection.execute(
                """INSERT INTO track_preferences(video_id, viewer, scope, settings)
                   SELECT id, ?, ?, ? FROM videos WHERE id=? AND status='available'
                   ON CONFLICT(video_id, viewer) DO UPDATE SET
                     scope=excluded.scope, settings=excluded.settings""",
                (viewer, scope, json.dumps(settings), video_id),
            ).rowcount)

    def save_playback(
        self, viewer: str, video_id: int, *, position: float = 0,
        duration: float | None = None, watched: bool = False,
    ) -> bool:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute(
                "SELECT 1 FROM videos WHERE id=? AND status='available'", (video_id,)
            ).fetchone():
                return False
            if position == 0 and not watched:
                connection.execute(
                    "DELETE FROM playback WHERE viewer=? AND video_id=?", (viewer, video_id)
                )
            else:
                connection.execute(
                    """INSERT INTO playback(
                        viewer, video_id, position_seconds, playback_duration, watched, last_played_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(viewer, video_id) DO UPDATE SET
                        position_seconds=excluded.position_seconds,
                        playback_duration=excluded.playback_duration,
                        watched=excluded.watched, last_played_at=excluded.last_played_at""",
                    (viewer, video_id, 0 if watched else position, duration, int(watched),
                     datetime.now(UTC).isoformat()),
                )
        return True

    def list_collections(
        self, video_id: int | None = None, *, limit: int = -1,
    ) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT c.id, c.name, c.description, COUNT(v.id) AS video_count,
                   COALESCE(SUM(v.duration_seconds), 0) AS duration_seconds,
                   EXISTS(SELECT 1 FROM collection_videos
                       WHERE collection_id=c.id AND video_id=?) AS contains_video,
                   (SELECT json_group_array(json_object(
                       'id', cover.id, 'thumbnail_version', cover.thumbnail_version))
                    FROM (SELECT m.id, m.thumbnail_version FROM collection_videos cv
                          JOIN videos m ON m.id=cv.video_id AND m.status='available'
                          WHERE cv.collection_id=c.id ORDER BY cv.position, cv.video_id LIMIT 3) cover
                   ) AS covers
                   FROM collections c
                   LEFT JOIN collection_videos links ON links.collection_id=c.id
                   LEFT JOIN videos v ON v.id=links.video_id AND v.status='available'
                   GROUP BY c.id ORDER BY c.updated_at DESC, c.id DESC LIMIT ?""",
                (video_id, limit),
            ).fetchall()
        return [{**row, "covers": json.loads(row["covers"])} for row in rows]

    def save_collection(
        self, *, collection_id: int | None = None, name: str | None = None,
        video_ids: list[int] | None = None, remove: bool = False,
        description: str | None = None,
    ) -> int:
        """Create, rename or update membership in one transaction, without touching files."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as connection:
            try:
                if collection_id is None:
                    cursor = connection.execute(
                        "INSERT INTO collections(name, description, updated_at) VALUES (?, ?, ?)",
                        (name, description or "", now)
                    )
                    collection_id = cursor.lastrowid
                else:
                    cursor = connection.execute(
                        "UPDATE collections SET name=COALESCE(?, name), "
                        "description=COALESCE(?, description), updated_at=? WHERE id=?",
                        (name, description, now, collection_id),
                    )
                    if not cursor.rowcount:
                        raise LookupError("Collection not found")
            except sqlite3.IntegrityError as exc:
                raise ValueError("A collection with that name already exists") from exc
            if video_ids:
                links = [(collection_id, video_id) for video_id in dict.fromkeys(video_ids)]
                if remove:
                    connection.executemany(
                        "DELETE FROM collection_videos WHERE collection_id=? AND video_id=?", links
                    )
                else:
                    placeholders = ",".join("?" for _ in video_ids)
                    available = connection.execute(
                        f"SELECT COUNT(*) FROM videos WHERE status='available' "
                        f"AND id IN ({placeholders})", video_ids
                    ).fetchone()[0]
                    if available != len(links):
                        raise LookupError("One or more videos are no longer available")
                    last = connection.execute(
                        "SELECT COALESCE(MAX(position), 0) FROM collection_videos WHERE collection_id=?",
                        (collection_id,),
                    ).fetchone()[0]
                    connection.executemany(
                        "INSERT OR IGNORE INTO collection_videos(collection_id, video_id, position) "
                        "VALUES (?, ?, ?)",
                        [(*link, i) for i, link in enumerate(links, start=last + 1)],
                    )
        return collection_id

    def move_collection_video(self, collection_id: int, video_id: int, position: int) -> None:
        """Move within the playable sequence. Gaps and temporarily missing files are valid."""
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            members = (
                "SELECT cv.position FROM collection_videos cv JOIN videos v ON cv.video_id=v.id "
                "WHERE cv.collection_id=? AND v.status='available'"
            )
            previous = connection.execute(
                members + " AND cv.video_id=?", (collection_id, video_id)
            ).fetchone()
            destination = connection.execute(
                members + " ORDER BY cv.position, cv.video_id LIMIT 1 OFFSET ?",
                (collection_id, position - 1),
            ).fetchone()
            if previous is None or destination is None:
                raise LookupError("Video or position no longer available. Refresh the collection.")
            old, new = previous[0], destination[0]
            if new == old:
                return
            connection.execute(
                """UPDATE collection_videos SET position=position+?
                   WHERE collection_id=? AND position BETWEEN ? AND ? AND video_id!=?""",
                (1 if old > new else -1, collection_id, min(old, new), max(old, new), video_id),
            )
            connection.execute(
                "UPDATE collection_videos SET position=? WHERE collection_id=? AND video_id=?",
                (new, collection_id, video_id),
            )
            connection.execute(
                "UPDATE collections SET updated_at=? WHERE id=?",
                (datetime.now(UTC).isoformat(), collection_id),
            )

    def delete_collection(self, collection_id: int) -> bool:
        with self.connect() as connection:
            return bool(connection.execute(
                "DELETE FROM collections WHERE id=?", (collection_id,)
            ).rowcount)

    def set_display_title(self, video_id: int, title: str | None) -> bool:
        with self.connect() as connection:
            return bool(connection.execute(
                "UPDATE videos SET display_title=?, updated_at=? WHERE id=? AND status='available'",
                (title, utc_now(), video_id),
            ).rowcount)

    def set_video_favorite(
        self, video_id: int, favorite: bool, *, viewer: str | None = None
    ) -> dict[str, Any] | None:
        now = utc_now()
        with self.connect() as connection:
            cursor = connection.execute(
                """UPDATE videos
                SET favorite=?,
                    favorited_at=CASE WHEN ?=1 THEN COALESCE(favorited_at, ?) ELSE NULL END,
                    updated_at=?
                WHERE id=?""",
                (int(favorite), int(favorite), now, now, video_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_video(video_id, viewer=viewer)

    def set_video_status(
        self,
        video_id: int,
        status: str,
        *,
        file_path: str | None = None,
        metadata_path: str | None = None,
    ) -> None:
        now = utc_now()
        with self.connect() as connection:
            connection.execute(
                """UPDATE videos SET status=?, file_path=COALESCE(?, file_path),
                metadata_path=COALESCE(?, metadata_path),
                downloaded_at=CASE WHEN ?='available' THEN COALESCE(downloaded_at, ?) ELSE downloaded_at END,
                updated_at=? WHERE id=?""",
                (status, file_path, metadata_path, status, now, now, video_id),
            )

    def update_video_file_details(
        self,
        video_id: int,
        *,
        duration_seconds: float | None = None,
        thumbnail_path: str | None = None,
        file_size_bytes: int | None = None,
        thumbnail_changed: bool = False,
        catalog_fields: dict[str, Any] | None = None,
    ) -> None:
        fields = ["updated_at=?"]
        values: list[Any] = [utc_now()]
        if catalog_fields:
            fields.append("raw_metadata_json=json_patch(raw_metadata_json, ?)")
            values.append(json.dumps(catalog_fields))
        if duration_seconds is not None:
            duration = finite_duration(duration_seconds)
            if duration is not None:
                fields.append("duration_seconds=?")
                values.append(duration)
        if thumbnail_path is not None:
            fields.append(
                "thumbnail_version=thumbnail_version + "
                "CASE WHEN thumbnail_path IS NOT ? OR ? THEN 1 ELSE 0 END"
            )
            values.extend([thumbnail_path, int(thumbnail_changed)])
            fields.append("thumbnail_path=?")
            values.append(thumbnail_path)
        if file_size_bytes is not None:
            fields.append("file_size_bytes=?")
            values.append(max(0, int(file_size_bytes)))
        values.append(video_id)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE videos SET {', '.join(fields)} WHERE id=?", values
            )
            if catalog_fields and (catalog_fields.get("album") or catalog_fields.get("series")):
                row = connection.execute(
                    "SELECT c.name FROM videos v LEFT JOIN creators c ON c.id=v.creator_id "
                    "WHERE v.id=? AND v.status='available'", (video_id,),
                ).fetchone()
                if row:
                    if catalog_fields.get("album"):
                        save_album(connection, video_id, catalog_fields, row[0])
                    if item := episode(catalog_fields):
                        detect_episode(connection, video_id, item)

    def update_video_remote_details(
        self,
        video_id: int,
        *,
        thumbnail_url: str | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        fields = ["updated_at=?"]
        values: list[Any] = [utc_now()]
        if thumbnail_url is not None:
            fields.append("thumbnail_url=?")
            values.append(thumbnail_url)
        if duration_seconds is not None:
            duration = finite_duration(duration_seconds)
            if duration is not None:
                fields.append("duration_seconds=?")
                values.append(duration)
        values.append(video_id)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE videos SET {', '.join(fields)} WHERE id=?", values
            )

    def mark_video_ignored(self, video_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                """UPDATE videos SET status='ignored', file_path=NULL, metadata_path=NULL,
                thumbnail_path=NULL, file_size_bytes=NULL, updated_at=? WHERE id=?""",
                (utc_now(), video_id),
            )

    def available_videos_for_repair(
        self, video_ids: list[int] | None = None
    ) -> list[dict[str, Any]]:
        where = ["v.status='available'", "v.file_path IS NOT NULL"]
        values: list[Any] = []
        if video_ids is not None:
            if not video_ids:
                return []
            where.append(f"v.id IN ({','.join('?' for _ in video_ids)})")
            values.extend(video_ids)
        with self.connect() as connection:
            rows = connection.execute(
                f"""SELECT v.*, c.name AS creator_name, i.art_index
                FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
                LEFT JOIN media_inspections i ON i.video_id=v.id
                WHERE {' AND '.join(where)} ORDER BY v.id""",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def short_video_candidates(self, max_duration_seconds: float) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT v.*, c.name AS creator_name
                FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
                WHERE v.status='available' AND v.file_path IS NOT NULL
                  AND v.duration_seconds IS NOT NULL AND v.duration_seconds < ?
                ORDER BY v.duration_seconds, v.id""",
                (max_duration_seconds,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _source_filters(
        status: str, category: str, plugin_id: str, core_only: bool, query: str, mode: str,
    ) -> tuple[str, list[Any]]:
        filters: list[str] = []
        values: list[Any] = []
        for field, value in (("status", status), ("category", category), ("plugin_id", plugin_id)):
            if value:
                filters.append(f"s.{field}=?")
                values.append(value)
        if core_only:
            filters.append("s.plugin_id IS NULL")
        if query.strip():
            filters.append(
                "(instr(lower(s.title), lower(?)) OR instr(lower(s.url), lower(?)) "
                "OR instr(lower(c.name), lower(?)))"
            )
            values.extend([query.strip()] * 3)
        if mode == "paused":
            filters.append("s.enabled=0")
        elif mode in ("auto", "manual"):
            filters.append("s.enabled=1 AND s.auto_download=?")
            values.append(int(mode == "auto"))
        return ("WHERE " + " AND ".join(filters) if filters else ""), values

    def list_sources(
        self,
        limit: int = 1_000,
        offset: int = 0,
        status: str = "",
        category: str = "",
        plugin_id: str = "",
        core_only: bool = False,
        include_private: bool = True,
        query: str = "",
        mode: str = "",
    ) -> list[dict[str, Any]]:
        where, values = self._source_filters(status, category, plugin_id, core_only, query, mode)
        source_columns = (
            "s.*"
            if include_private
            else """s.id, s.url, s.kind, s.title, s.creator_id, s.enabled,
                s.auto_download, s.category, s.plugin_id, s.status,
                s.last_checked_at, s.created_at, s.updated_at"""
        )
        # Aggregate only the requested page, even on a full server.
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                WITH page AS (
                    SELECT {source_columns}, c.name AS creator_name
                    FROM sources s LEFT JOIN creators c ON c.id=s.creator_id
                    {where}
                    ORDER BY s.created_at DESC, s.id DESC LIMIT ? OFFSET ?
                )
                SELECT s.*, COUNT(sv.video_id) AS video_count,
                    SUM(CASE WHEN v.status='available' THEN 1 ELSE 0 END) AS available_count,
                    MAX(CASE WHEN v.status='available' THEN v.id END) AS cover_id,
                    (
                        SELECT j.error FROM jobs j
                        WHERE j.source_id=s.id AND j.kind='sync_source'
                          AND j.status='failed'
                        ORDER BY j.created_at DESC LIMIT 1
                    ) AS last_sync_error,
                    (
                        SELECT j.finished_at FROM jobs j
                        WHERE j.source_id=s.id AND j.kind='sync_source'
                          AND j.status='failed'
                        ORDER BY j.created_at DESC LIMIT 1
                    ) AS last_sync_error_at
                FROM page s
                LEFT JOIN source_videos sv ON sv.source_id=s.id
                LEFT JOIN videos v ON v.id=sv.video_id
                GROUP BY s.id ORDER BY s.created_at DESC, s.id DESC
                """,
                [*values, limit, offset],
            ).fetchall()
            return self._with_covers(connection, rows)

    @staticmethod
    def _with_covers(
        connection: sqlite3.Connection, rows: list[sqlite3.Row],
    ) -> list[dict[str, Any]]:
        items = [dict(row) for row in rows]
        ids = list({row["cover_id"] for row in rows if row["cover_id"]})
        versions: dict[int, int] = {}
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            versions.update(connection.execute(
                f"SELECT id, thumbnail_version FROM videos WHERE id IN ({','.join('?' for _ in batch)})",
                batch,
            ).fetchall())
        for item in items:
            cover = item.pop("cover_id")
            item["cover"] = {"id": cover, "thumbnail_version": versions[cover]} if cover in versions else None
        return items

    def count_sources(
        self,
        status: str = "",
        category: str = "",
        plugin_id: str = "",
        core_only: bool = False,
        query: str = "",
        mode: str = "",
    ) -> int:
        where, values = self._source_filters(status, category, plugin_id, core_only, query, mode)
        creator_join = "LEFT JOIN creators c ON c.id=s.creator_id" if query.strip() else ""
        with self.connect() as connection:
            return connection.execute(
                f"SELECT COUNT(*) FROM sources s {creator_join} {where}", values
            ).fetchone()[0]

    @staticmethod
    def _video_filters(
        *,
        query: str = "",
        status: str = "",
        creator_id: int | None = None,
        tag: str = "",
        curation: str = "",
        file_format: str = "",
        min_duration_seconds: float | None = None,
        max_duration_seconds: float | None = None,
        pending_download: bool = False,
        favorite: bool = False,
        watch_state: str = "",
        watch_later: bool = False,
        collection_id: int | None = None,
        exclude_collection_id: int | None = None,
        source_id: int | None = None,
    ) -> tuple[list[str], list[Any]]:
        where = ["1=1"]
        values: list[Any] = []
        clean_query = query.strip()
        if len(clean_query) >= 3:
            where.append(
                "v.id IN (SELECT rowid FROM video_search WHERE video_search MATCH ?)"
            )
            values.append(f'"{clean_query.replace(chr(34), chr(34) * 2)}"')
        elif clean_query:
            where.append(
                "(v.title LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\' "
                "OR v.media_id LIKE ? ESCAPE '\\' OR v.display_title LIKE ? ESCAPE '\\')"
            )
            escaped = clean_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            search = f"%{escaped}%"
            values.extend([search, search, search, search])
        if status:
            where.append("v.status=?")
            values.append(status)
        else:
            where.append("v.status!='ignored'")
        if creator_id is not None:
            where.append("v.creator_id=?")
            values.append(creator_id)
        if tag:
            where.append(
                """v.id IN (SELECT video_id FROM video_labels WHERE name=?
                   UNION ALL SELECT video_id FROM imported_video_tags WHERE name=?)"""
            )
            values.extend([tag.strip(), tag.strip()])
        if curation:
            where.append(CURATION_FILTERS[curation])
        if file_format:
            formats = FORMAT_GROUPS.get(file_format, (file_format,))
            where.append("v.media_format IN (" + ",".join("?" for _ in formats) + ")")
            values.extend(formats)
        if min_duration_seconds is not None:
            where.append("v.duration_seconds IS NOT NULL AND v.duration_seconds > ?")
            values.append(min_duration_seconds)
        if max_duration_seconds is not None:
            where.append("v.duration_seconds IS NOT NULL AND v.duration_seconds < ?")
            values.append(max_duration_seconds)
        if pending_download:
            where.append("v.status NOT IN ('available', 'ignored')")
        if favorite:
            where.append("v.favorite=1")
        if watch_state == "in_progress":
            where.append("p.watched=0 AND p.position_seconds>0")
        elif watch_state == "watched":
            where.append("p.watched=1")
        elif watch_state == "unplayed":
            where.append("p.video_id IS NULL")
        if collection_id is not None:
            where.append("v.id IN (SELECT video_id FROM collection_videos WHERE collection_id=?)")
            values.append(collection_id)
        if exclude_collection_id is not None:
            where.append("v.id NOT IN (SELECT video_id FROM collection_videos WHERE collection_id=?)")
            values.append(exclude_collection_id)
        if source_id is not None:
            where.append("v.id IN (SELECT video_id FROM source_videos WHERE source_id=?)")
            values.append(source_id)
        return where, values

    def list_videos(
        self,
        *,
        viewer: str | None = None,
        query: str = "",
        status: str = "",
        creator_id: int | None = None,
        tag: str = "",
        curation: str = "",
        file_format: str = "",
        min_duration_seconds: float | None = None,
        max_duration_seconds: float | None = None,
        pending_download: bool = False,
        favorite: bool = False,
        watch_state: str = "",
        watch_later: bool = False,
        collection_id: int | None = None,
        exclude_collection_id: int | None = None,
        source_id: int | None = None,
        sort: str = "downloaded",
        limit: int = 100,
        offset: int = 0,
        include_private: bool = True,
        mix_seconds: int | None = None,
        video_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        where, values = self._video_filters(
            query=query,
            status=status,
            creator_id=creator_id,
            tag=tag,
            curation=curation,
            file_format=file_format,
            min_duration_seconds=min_duration_seconds,
            max_duration_seconds=max_duration_seconds,
            pending_download=pending_download,
            favorite=favorite,
            watch_state=watch_state,
            watch_later=watch_later,
            collection_id=None if sort == "collection" else collection_id,
            exclude_collection_id=exclude_collection_id,
            source_id=source_id,
        )
        upload_order = VIDEO_UPLOAD_DATE_SQL.format(prefix="v.")
        order_by = {
            "newest": f"{upload_order} DESC, v.id DESC",
            "oldest": f"{upload_order} ASC, v.id ASC",
            "creator": f"c.name COLLATE NOCASE, {upload_order} DESC, v.id DESC",
            "title": "COALESCE(v.display_title, v.title) COLLATE NOCASE, v.id ASC",
            "downloaded": "COALESCE(v.downloaded_at, v.discovered_at) DESC, v.id DESC",
            "shortest": "v.duration_seconds IS NULL, v.duration_seconds, v.title COLLATE NOCASE, v.id ASC",
            "longest": "v.duration_seconds IS NULL, v.duration_seconds DESC, v.title COLLATE NOCASE, v.id ASC",
            "played": "p.last_played_at DESC, " + (
                "p.video_id DESC" if watch_state in ("history", "in_progress", "watched")
                else "v.id DESC"
            ),
            "saved": "w.saved_at DESC, " + ("w.video_id DESC" if watch_later else "v.id DESC"),
            "largest": "v.file_size_bytes DESC, v.id DESC",
            "favorited": "v.favorited_at DESC, v.id DESC",
        }.get(sort, "COALESCE(v.downloaded_at, v.discovered_at) DESC, v.id DESC")
        collection_join = ""
        if sort == "collection" and collection_id is not None:
            collection_join = "JOIN collection_videos cv ON cv.video_id=v.id AND cv.collection_id=?"
            values.insert(0, collection_id)
            order_by = "cv.position, cv.video_id"
        if video_ids is not None:
            if not video_ids:
                return []
            where.append(f"v.id IN ({','.join('?' for _ in video_ids)})")
            values.extend(video_ids)
        if mix_seconds is not None:
            # Sample only eligible titles and keep the result bounded even on large shelves.
            where.append("v.duration_seconds > 0 AND v.duration_seconds <= ?")
            values.append(mix_seconds)
            order_by = "RANDOM()"
        video_columns = (
            "v.*, c.name AS creator_name, c.slug AS creator_slug, "
            "c.directory_name AS creator_directory"
            if include_private
            else """v.id, v.extractor, v.media_id, v.source_url, v.title, v.display_title,
                v.creator_id, v.upload_date, v.duration_seconds, v.thumbnail_url,
                v.thumbnail_version, (v.thumbnail_path IS NOT NULL) AS has_local_cover,
                v.media_format, v.file_size_bytes, v.favorite, v.favorited_at,
                v.status, v.imported, v.discovered_at, v.downloaded_at, v.updated_at,
                c.name AS creator_name"""
        )
        values.extend([limit, offset])
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT {video_columns}, {PLAYBACK_COLUMNS}
                FROM videos v LEFT JOIN creators c ON c.id=v.creator_id
                {_viewer_joins(watch_state, watch_later)} {collection_join}
                WHERE {' AND '.join(where)}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                [viewer, viewer, *values],
            ).fetchall()
        return [dict(row) for row in rows]

    def count_videos(
        self,
        *,
        viewer: str | None = None,
        query: str = "",
        status: str = "",
        creator_id: int | None = None,
        tag: str = "",
        curation: str = "",
        file_format: str = "",
        min_duration_seconds: float | None = None,
        max_duration_seconds: float | None = None,
        pending_download: bool = False,
        favorite: bool = False,
        watch_state: str = "",
        watch_later: bool = False,
        collection_id: int | None = None,
        exclude_collection_id: int | None = None,
        source_id: int | None = None,
    ) -> int:
        where, values = self._video_filters(
            query=query,
            status=status,
            creator_id=creator_id,
            tag=tag,
            curation=curation,
            file_format=file_format,
            min_duration_seconds=min_duration_seconds,
            max_duration_seconds=max_duration_seconds,
            pending_download=pending_download,
            favorite=favorite,
            watch_state=watch_state,
            watch_later=watch_later,
            collection_id=collection_id,
            exclude_collection_id=exclude_collection_id,
            source_id=source_id,
        )
        with self.connect() as connection:
            creator_join = (
                "LEFT JOIN creators c ON c.id=v.creator_id"
                if 0 < len(query.strip()) < 3 else ""
            )
            viewer_joins = _viewer_joins(watch_state, watch_later, count=True)
            if watch_state:
                values.insert(0, viewer)
            if watch_later:
                values.insert(0, viewer)
            row = connection.execute(
                f"""SELECT COUNT(*) AS count
                FROM videos v {creator_join} {viewer_joins}
                WHERE {' AND '.join(where)}""",
                values,
            ).fetchone()
        return int(row["count"])

    def thumbnail_cache_candidates(
        self,
        *,
        before_id: int | None = None,
        limit: int = 250,
    ) -> list[dict[str, Any]]:
        where = ["status='available'", "(thumbnail_path IS NOT NULL OR file_path IS NOT NULL)"]
        values: list[Any] = []
        if before_id is not None:
            where.append("id < ?")
            values.append(before_id)
        values.append(limit)
        with self.connect() as connection:
            rows = connection.execute(
                f"""SELECT id, file_path, thumbnail_path, thumbnail_version
                FROM videos WHERE {' AND '.join(where)}
                ORDER BY id DESC LIMIT ?""",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def count_thumbnail_cache_candidates(self) -> int:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT COUNT(*) AS count FROM videos
                WHERE status='available'
                  AND (thumbnail_path IS NOT NULL OR file_path IS NOT NULL)"""
            ).fetchone()
        return int(row["count"])

    def list_creators(self, *, include_excluded: bool = False) -> list[dict[str, Any]]:
        excluded_clause = "" if include_excluded else "WHERE c.excluded=0"
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT c.*, COUNT(v.id) AS video_count,
                  MAX(CASE WHEN v.status='available' THEN v.id END) AS cover_id,
                  SUM(CASE WHEN v.status='available' THEN 1 ELSE 0 END) AS available_count
                FROM creators c
                LEFT JOIN videos v ON v.creator_id=c.id AND v.status!='ignored'
                {excluded_clause}
                GROUP BY c.id
                ORDER BY c.extractor COLLATE NOCASE, c.name COLLATE NOCASE
                """
            ).fetchall()
            account_rows = connection.execute(
                """SELECT id, creator_id, extractor, external_id, name, thumbnail_url, is_primary
                FROM creator_accounts
                ORDER BY creator_id, is_primary DESC, extractor COLLATE NOCASE, name COLLATE NOCASE"""
            ).fetchall()
            creators = self._with_covers(connection, rows)
        accounts_by_creator: dict[int, list[dict[str, Any]]] = {}
        for account in account_rows:
            values = dict(account)
            accounts_by_creator.setdefault(int(values["creator_id"]), []).append(values)
        for creator in creators:
            accounts = accounts_by_creator.get(int(creator["id"]), [])
            creator["accounts"] = accounts
            creator["account_count"] = len(accounts)
            creator["platforms"] = sorted(
                {str(account["extractor"]) for account in accounts}, key=str.casefold
            )
        return creators

    def get_creator(
        self, creator_id: int, *, include_excluded: bool = False
    ) -> dict[str, Any] | None:
        excluded_clause = "" if include_excluded else "AND c.excluded=0"
        with self.connect() as connection:
            row = connection.execute(
                f"""SELECT c.*, COUNT(v.id) AS video_count,
                    SUM(CASE WHEN v.status='available' THEN 1 ELSE 0 END) AS available_count
                FROM creators c
                LEFT JOIN videos v ON v.creator_id=c.id AND v.status!='ignored'
                WHERE c.id=? {excluded_clause}
                GROUP BY c.id""",
                (creator_id,),
            ).fetchone()
            if row is None:
                return None
            account_rows = connection.execute(
                """SELECT id, creator_id, extractor, external_id, name, thumbnail_url,
                    is_primary, created_at, updated_at
                FROM creator_accounts WHERE creator_id=?
                ORDER BY is_primary DESC, extractor COLLATE NOCASE, name COLLATE NOCASE""",
                (creator_id,),
            ).fetchall()
        creator = dict(row)
        accounts = [dict(account) for account in account_rows]
        creator["accounts"] = accounts
        creator["account_count"] = len(accounts)
        creator["platforms"] = sorted(
            {str(account["extractor"]) for account in accounts}, key=str.casefold
        )
        return creator

    def set_creator_excluded(self, creator_id: int, excluded: bool) -> bool:
        with self.connect() as connection:
            cursor = connection.execute(
                "UPDATE creators SET excluded=?, updated_at=? WHERE id=?",
                (int(excluded), utc_now(), creator_id),
            )
        return cursor.rowcount > 0

    def creator_deletion_preview(self, creator_id: int) -> dict[str, Any] | None:
        creator = self.get_creator(creator_id)
        if creator is None:
            return None
        with self.connect() as connection:
            videos = connection.execute(
                """SELECT v.*, c.name AS creator_name
                FROM videos v JOIN creators c ON c.id=v.creator_id
                WHERE v.creator_id=? AND v.status!='ignored'
                ORDER BY v.status='available' DESC,
                    COALESCE(v.upload_date, v.discovered_at) DESC, v.id""",
                (creator_id,),
            ).fetchall()
            sources = connection.execute(
                """SELECT id, title, kind, url FROM sources
                WHERE creator_id=? ORDER BY created_at, id""",
                (creator_id,),
            ).fetchall()
        values = [dict(video) for video in videos]
        available = [
            video for video in values
            if video["status"] == "available" and video.get("file_path")
        ]
        review_context = {
            "creator_id": creator_id,
            "source_ids": [int(source["id"]) for source in sources],
        }
        return {
            "creator": creator,
            "video_count": len(values),
            "available_count": len(available),
            "source_count": len(sources),
            "total_bytes": sum(int(video.get("file_size_bytes") or 0) for video in available),
            "available_video_ids": [int(video["id"]) for video in available],
            "review_token": deletion_review_token(values, context=review_context),
            "_review_videos": values,
            "samples": values[:50],
            "sources": [dict(source) for source in sources],
        }

    def finalize_creator_deletion(self, creator_id: int) -> dict[str, int]:
        now = utc_now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            creator = connection.execute(
                "SELECT id FROM creators WHERE id=?", (creator_id,)
            ).fetchone()
            if creator is None:
                return {"videos_ignored": 0, "sources_removed": 0, "jobs_cancelled": 0}
            video_rows = connection.execute(
                "SELECT id FROM videos WHERE creator_id=?", (creator_id,)
            ).fetchall()
            source_rows = connection.execute(
                "SELECT id FROM sources WHERE creator_id=?", (creator_id,)
            ).fetchall()
            video_ids = [int(row["id"]) for row in video_rows]
            source_ids = [int(row["id"]) for row in source_rows]
            job_clauses: list[str] = []
            job_values: list[Any] = [now]
            if video_ids:
                job_clauses.append(f"video_id IN ({','.join('?' for _ in video_ids)})")
                job_values.extend(video_ids)
            if source_ids:
                job_clauses.append(f"source_id IN ({','.join('?' for _ in source_ids)})")
                job_values.extend(source_ids)
            jobs_cancelled = 0
            if job_clauses:
                cursor = connection.execute(
                    f"""UPDATE jobs SET status='cancelled', finished_at=?,
                    message='Cancelled because the creator was deleted'
                    WHERE status='queued' AND ({' OR '.join(job_clauses)})""",
                    job_values,
                )
                jobs_cancelled = cursor.rowcount
            sources_removed = connection.execute(
                "DELETE FROM sources WHERE creator_id=?", (creator_id,)
            ).rowcount
            videos_ignored = connection.execute(
                """UPDATE videos SET status='ignored', file_path=NULL, metadata_path=NULL,
                thumbnail_path=NULL, file_size_bytes=NULL, updated_at=? WHERE creator_id=?""",
                (now, creator_id),
            ).rowcount
            connection.execute(
                "UPDATE creators SET excluded=1, updated_at=? WHERE id=?", (now, creator_id)
            )
        return {
            "videos_ignored": videos_ignored,
            "sources_removed": sources_removed,
            "jobs_cancelled": jobs_cancelled,
        }

    def merge_creators(self, source_creator_id: int, target_creator_id: int) -> dict[str, Any]:
        if source_creator_id == target_creator_id:
            raise ValueError("Choose two different creators to merge")
        now = utc_now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            source = connection.execute(
                "SELECT * FROM creators WHERE id=? AND excluded=0", (source_creator_id,)
            ).fetchone()
            target = connection.execute(
                "SELECT * FROM creators WHERE id=? AND excluded=0", (target_creator_id,)
            ).fetchone()
            if source is None:
                raise LookupError("Creator to merge was not found")
            if target is None:
                raise LookupError("Creator to keep was not found")

            source_count = connection.execute(
                "SELECT COUNT(*) AS value FROM sources WHERE creator_id=?", (source_creator_id,)
            ).fetchone()
            video_rows = connection.execute(
                "SELECT id, title FROM videos WHERE creator_id=?", (source_creator_id,)
            ).fetchall()
            account_count = connection.execute(
                "SELECT COUNT(*) AS value FROM creator_accounts WHERE creator_id=?",
                (source_creator_id,),
            ).fetchone()

            connection.execute(
                """UPDATE creators
                SET thumbnail_url=COALESCE(thumbnail_url, ?),
                    directory_name=COALESCE(directory_name, ?), updated_at=?
                WHERE id=?""",
                (source["thumbnail_url"], source["directory_name"], now, target_creator_id),
            )
            connection.execute(
                """UPDATE creator_accounts
                SET creator_id=?, is_primary=0, updated_at=? WHERE creator_id=?""",
                (target_creator_id, now, source_creator_id),
            )
            connection.execute(
                "UPDATE sources SET creator_id=?, updated_at=? WHERE creator_id=?",
                (target_creator_id, now, source_creator_id),
            )
            connection.executemany(
                "UPDATE videos SET creator_id=?, content_key=?, updated_at=? WHERE id=?",
                [
                    (
                        target_creator_id,
                        content_key(str(target["name"]), str(video["title"])),
                        now,
                        int(video["id"]),
                    )
                    for video in video_rows
                ],
            )
            connection.execute("DELETE FROM creators WHERE id=?", (source_creator_id,))

        creator = self.get_creator(target_creator_id)
        assert creator is not None
        return {
            "creator": creator,
            "merged_creator_id": source_creator_id,
            "sources_moved": int(source_count["value"] if source_count else 0),
            "videos_moved": len(video_rows),
            "accounts_moved": int(account_count["value"] if account_count else 0),
        }

    def list_tags(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                WITH totals AS (
                    SELECT name, COUNT(*) AS total, SUM(status='available') AS ready
                    FROM imported_video_tags WHERE status!='ignored' GROUP BY name
                    UNION ALL
                    SELECT l.name, COUNT(*), SUM(v.status='available') FROM video_labels l
                    JOIN videos v ON v.id=l.video_id WHERE v.status!='ignored'
                      AND NOT EXISTS (SELECT 1 FROM imported_video_tags t
                                      WHERE t.video_id=l.video_id AND t.name=l.name)
                    GROUP BY l.name
                )
                SELECT MIN(name) AS name, SUM(total) AS video_count, SUM(ready) AS available_count
                FROM totals
                GROUP BY name COLLATE NOCASE
                ORDER BY video_count DESC, name COLLATE NOCASE
                """
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _job_filters(
        kind: str = "", exclude_kind: str = "", status: str = "", query: str = "",
    ) -> tuple[list[str], list[Any]]:
        where = ["1=1"]
        values: list[Any] = []
        if kind:
            where.append("j.kind=?")
            values.append(kind)
        if exclude_kind:
            where.append("j.kind!=?")
            values.append(exclude_kind)
        if status == "active":
            where.append("j.status IN ('queued', 'running')")
        elif status:
            where.append("j.status=?")
            values.append(status)
        if query.strip():
            where.append(
                "(instr(lower(v.title), lower(?)) OR instr(lower(v.display_title), lower(?)) "
                "OR instr(lower(c.name), lower(?)) OR instr(lower(s.title), lower(?)))"
            )
            values.extend([query.strip()] * 4)
        return where, values

    _job_tables = """jobs j LEFT JOIN videos v ON v.id=j.video_id
                LEFT JOIN sources s ON s.id=j.source_id
                LEFT JOIN creators c ON c.id=COALESCE(v.creator_id, s.creator_id)"""

    def list_jobs(
        self,
        limit: int = 100,
        offset: int = 0,
        *,
        kind: str = "",
        exclude_kind: str = "",
        active_first: bool = False,
        include_payload: bool = True,
        status: str = "",
        query: str = "",
    ) -> list[dict[str, Any]]:
        where, values = self._job_filters(kind, exclude_kind, status, query)
        order_by = (
            "CASE j.status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, "
            "CASE WHEN j.status IN ('running', 'queued') THEN j.created_at END, "
            "COALESCE(j.finished_at, j.created_at) DESC, j.id DESC"
            if active_first
            else "j.created_at DESC, j.id DESC"
        )
        job_columns = (
            "j.*"
            if include_payload
            else """j.id, j.kind, j.status, j.source_id, j.video_id,
                j.progress, j.message, j.error, j.created_at, j.started_at,
                j.finished_at"""
        )
        values.extend([limit, offset])
        with self.connect() as connection:
            rows = connection.execute(
                f"""SELECT {job_columns}, COALESCE(v.display_title, v.title) AS video_title,
                    v.status AS video_status,
                    v.thumbnail_url AS video_thumbnail_url,
                    v.thumbnail_path AS video_thumbnail_path,
                    v.thumbnail_version AS video_thumbnail_version,
                    v.file_size_bytes AS video_file_size_bytes,
                    v.duration_seconds AS video_duration_seconds,
                    c.id AS creator_id, c.name AS creator_name,
                    c.thumbnail_url AS creator_thumbnail_url,
                    s.title AS source_title
                FROM {self._job_tables}
                WHERE {' AND '.join(where)}
                ORDER BY {order_by} LIMIT ? OFFSET ?""",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def count_jobs(
        self, *, kind: str = "", exclude_kind: str = "", status: str = "", query: str = ""
    ) -> int:
        where, values = self._job_filters(kind, exclude_kind, status, query)
        tables = self._job_tables if query.strip() else "jobs j"
        with self.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM {tables} WHERE {' AND '.join(where)}",
                values,
            ).fetchone()
        return int(row["count"])

    def job_status_counts(self, *, kind: str = "", exclude_kind: str = "") -> dict[str, int]:
        where, values = self._job_filters(kind, exclude_kind)
        counts = {status: 0 for status in ("queued", "running", "completed", "failed", "cancelled")}
        with self.connect() as connection:
            rows = connection.execute(
                f"""SELECT j.status, COUNT(*) AS count FROM jobs j
                WHERE {' AND '.join(where)} GROUP BY j.status""",
                values,
            ).fetchall()
        counts.update({str(row["status"]): int(row["count"]) for row in rows})
        return counts

    def library_report(self, viewer: str) -> dict[str, Any]:
        """Aggregate catalog metadata on demand. Do not stat files on a network drive."""
        checks = ", ".join(
            f"COUNT(*) FILTER (WHERE {condition}) AS {name}"
            for name, condition in CURATION_FILTERS.items()
        )
        with self.connect() as connection:
            row = connection.execute(
                f"""SELECT COUNT(*) AS available, COUNT(v.file_size_bytes) AS known_sizes,
                       SUM(CAST(v.file_size_bytes AS REAL)) AS bytes,
                       SUM(v.duration_seconds) AS duration_seconds,
                       COUNT(*) FILTER (WHERE p.watched=1) AS watched, {checks}
                    FROM videos v LEFT JOIN playback p ON p.video_id=v.id AND p.viewer=?
                    WHERE v.status='available'""", (viewer,)
            ).fetchone()
        return {
            **row, "duration_seconds": finite_duration(row["duration_seconds"]) or 0,
            "bytes": int(finite_duration(row["bytes"]) or 0),
        }

    def stats(self) -> dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT
                  (SELECT COUNT(*) FROM videos WHERE status!='ignored') AS videos,
                  (SELECT COUNT(*) FROM videos WHERE status='available') AS available,
                  (SELECT COUNT(*) FROM videos WHERE favorite=1 AND status!='ignored') AS favorites,
                  (SELECT COUNT(*) FROM videos
                    WHERE status NOT IN ('available', 'ignored')) AS new_videos,
                  (SELECT COUNT(*) FROM videos WHERE status='available'
                    AND duration_seconds IS NOT NULL AND duration_seconds < 30) AS short_available,
                  (SELECT COUNT(*) FROM sources WHERE enabled=1) AS sources,
                  (SELECT COUNT(*) FROM sources WHERE status='error') AS inaccessible_sources,
                  (SELECT COUNT(*) FROM creators WHERE excluded=0) AS creators,
                  (SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')) AS active_jobs
                """
            ).fetchone()
        return dict(row)
