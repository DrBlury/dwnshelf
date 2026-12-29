PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS creators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    extractor TEXT NOT NULL DEFAULT 'generic',
    external_id TEXT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL,
    directory_name TEXT,
    thumbnail_url TEXT,
    excluded INTEGER NOT NULL DEFAULT 0 CHECK (excluded IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (extractor, external_id),
    UNIQUE (slug)
);

CREATE TABLE IF NOT EXISTS creator_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creator_id INTEGER NOT NULL REFERENCES creators(id) ON DELETE CASCADE,
    extractor TEXT NOT NULL,
    external_id TEXT,
    name TEXT NOT NULL,
    thumbnail_url TEXT,
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (extractor, external_id)
);

CREATE INDEX IF NOT EXISTS idx_creator_accounts_creator
    ON creator_accounts(creator_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_creator_accounts_primary
    ON creator_accounts(creator_id) WHERE is_primary=1;

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('video', 'playlist', 'channel', 'unknown')),
    title TEXT NOT NULL,
    creator_id INTEGER REFERENCES creators(id) ON DELETE SET NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    auto_download INTEGER NOT NULL DEFAULT 1,
    category TEXT NOT NULL DEFAULT 'standard' CHECK (category IN ('standard', 'collection')),
    plugin_id TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    last_checked_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    extractor TEXT NOT NULL DEFAULT 'generic',
    media_id TEXT,
    source_url TEXT,
    title TEXT NOT NULL,
    display_title TEXT,
    creator_id INTEGER REFERENCES creators(id) ON DELETE SET NULL,
    upload_date TEXT,
    duration_seconds REAL,
    description TEXT,
    thumbnail_url TEXT,
    thumbnail_path TEXT,
    thumbnail_version INTEGER NOT NULL DEFAULT 0,
    file_path TEXT UNIQUE,
    file_size_bytes INTEGER,
    metadata_path TEXT,
    content_key TEXT,
    favorite INTEGER NOT NULL DEFAULT 0 CHECK (favorite IN (0, 1)),
    favorited_at TEXT,
    status TEXT NOT NULL DEFAULT 'discovered' CHECK (
        status IN ('discovered', 'queued', 'downloading', 'available', 'failed', 'ignored')
    ),
    imported INTEGER NOT NULL DEFAULT 0,
    raw_metadata_json TEXT NOT NULL DEFAULT '{}',
    discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    downloaded_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (extractor, media_id)
);

CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status);
CREATE INDEX IF NOT EXISTS idx_videos_content_key ON videos(content_key);
CREATE INDEX IF NOT EXISTS idx_videos_creator_status ON videos(creator_id, status);
CREATE INDEX IF NOT EXISTS idx_videos_status_newest
    ON videos(status, (CASE WHEN length(upload_date)=8 THEN
        substr(upload_date,1,4)||'-'||substr(upload_date,5,2)||'-'||substr(upload_date,7,2)
        ELSE COALESCE(upload_date,discovered_at) END) DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_videos_status_recently_added
    ON videos(status, COALESCE(downloaded_at, discovered_at) DESC, id DESC);

CREATE TABLE IF NOT EXISTS source_videos (
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source_id, video_id)
);

CREATE TABLE IF NOT EXISTS playback (
    viewer TEXT NOT NULL,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position_seconds REAL NOT NULL DEFAULT 0 CHECK (position_seconds >= 0),
    playback_duration REAL,
    watched INTEGER NOT NULL CHECK (watched IN (0, 1)),
    last_played_at TEXT NOT NULL,
    PRIMARY KEY (viewer, video_id)
);
CREATE INDEX IF NOT EXISTS idx_playback_recent
    ON playback(viewer, watched, last_played_at DESC, video_id DESC);
CREATE INDEX IF NOT EXISTS idx_playback_video ON playback(video_id);
CREATE INDEX IF NOT EXISTS idx_playback_history ON playback(viewer, last_played_at DESC, video_id DESC);

-- A paused viewer can change languages without creating a history entry.
CREATE TABLE IF NOT EXISTS track_preferences (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    viewer TEXT NOT NULL,
    scope TEXT NOT NULL,
    settings TEXT NOT NULL,
    PRIMARY KEY (video_id, viewer)
);

CREATE TABLE IF NOT EXISTS watch_later (
    viewer TEXT NOT NULL,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    saved_at TEXT NOT NULL,
    PRIMARY KEY (viewer, video_id)
);
CREATE INDEX IF NOT EXISTS idx_later_recent ON watch_later(viewer, saved_at DESC, video_id DESC);
CREATE INDEX IF NOT EXISTS idx_later_video ON watch_later(video_id);

-- A viewer's likes and playlists never change shared favorites or collections.
CREATE TABLE IF NOT EXISTS music_likes (
    viewer TEXT NOT NULL,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    liked_at TEXT NOT NULL,
    PRIMARY KEY (viewer, video_id)
);
CREATE INDEX IF NOT EXISTS idx_music_likes_recent
    ON music_likes(viewer, liked_at DESC, video_id DESC);
CREATE INDEX IF NOT EXISTS idx_music_likes_video ON music_likes(video_id);

CREATE TABLE IF NOT EXISTS music_playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    viewer TEXT NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE (viewer, name)
);
CREATE INDEX IF NOT EXISTS idx_music_playlists_recent
    ON music_playlists(viewer, updated_at DESC, id DESC);
CREATE TABLE IF NOT EXISTS music_playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES music_playlists(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position >= 1),
    PRIMARY KEY (playlist_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_music_tracks_video ON music_playlist_tracks(video_id);
CREATE INDEX IF NOT EXISTS idx_music_tracks_order
    ON music_playlist_tracks(playlist_id, position, video_id);

-- A music edit changes the shared catalog, keeping scanned tags intact for reset.
-- Title changes use videos.display_title, shared with the regular library.
CREATE TABLE IF NOT EXISTS music_overrides (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    artist TEXT NOT NULL,
    album_id TEXT,
    album_title TEXT,
    album_artist TEXT,
    year INTEGER,
    disc INTEGER,
    track INTEGER
);

-- One listening queue per profile. IDs preserve the same song in multiple positions.
CREATE TABLE IF NOT EXISTS music_resume (
    viewer TEXT PRIMARY KEY,
    revision TEXT NOT NULL,
    video_ids TEXT NOT NULL,
    queue_index INTEGER NOT NULL,
    seconds REAL NOT NULL,
    shuffle INTEGER NOT NULL,
    repeat_mode TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bookmarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    viewer TEXT NOT NULL,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position_ms INTEGER NOT NULL CHECK (position_ms >= 0),
    label TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (viewer, video_id, position_ms)
);
CREATE INDEX IF NOT EXISTS idx_bookmarks_video ON bookmarks(video_id);
CREATE INDEX IF NOT EXISTS idx_bookmarks_recent ON bookmarks(viewer, updated_at DESC, id DESC);

-- Only descriptions explicitly written by a library curator are shared.
-- Private extractor descriptions and every file on disk stay untouched.
-- A chosen cover is part of the library, independent of evictable caches.
CREATE TABLE IF NOT EXISTS video_posters (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    position_ms INTEGER NOT NULL CHECK (position_ms >= 0),
    jpeg BLOB NOT NULL CHECK (length(jpeg) BETWEEN 1 AND 1048576)
);
CREATE TRIGGER IF NOT EXISTS videos_drop_poster AFTER UPDATE OF status ON videos
WHEN NEW.status='ignored' BEGIN
    DELETE FROM video_posters WHERE video_id=NEW.id;
END;

CREATE TABLE IF NOT EXISTS video_notes (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    synopsis TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS video_labels (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (video_id, name)
);
CREATE INDEX IF NOT EXISTS idx_video_labels_name ON video_labels(name, video_id);

-- Avoid parsing every extractor document for each tag filter. Manual labels
-- stay separate, so refreshing a source cannot overwrite the user's edits.
CREATE TABLE IF NOT EXISTS imported_video_tags (
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    status TEXT NOT NULL,
    PRIMARY KEY (video_id, name)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_imported_tags_name ON imported_video_tags(name, video_id, status);
CREATE TRIGGER IF NOT EXISTS videos_tags_insert AFTER INSERT ON videos BEGIN
    INSERT INTO imported_video_tags(video_id, name, status)
    SELECT DISTINCT NEW.id, trim(value) COLLATE NOCASE, NEW.status FROM json_each(
        CASE WHEN json_valid(NEW.raw_metadata_json) THEN NEW.raw_metadata_json END, '$.tags'
    ) WHERE type='text' AND length(trim(value)) BETWEEN 1 AND 100;
END;
CREATE TRIGGER IF NOT EXISTS videos_tags_update AFTER UPDATE OF raw_metadata_json ON videos
WHEN OLD.raw_metadata_json IS NOT NEW.raw_metadata_json BEGIN
    DELETE FROM imported_video_tags WHERE video_id=NEW.id;
    INSERT INTO imported_video_tags(video_id, name, status)
    SELECT DISTINCT NEW.id, trim(value) COLLATE NOCASE, NEW.status FROM json_each(
        CASE WHEN json_valid(NEW.raw_metadata_json) THEN NEW.raw_metadata_json END, '$.tags'
    ) WHERE type='text' AND length(trim(value)) BETWEEN 1 AND 100;
END;

CREATE TRIGGER IF NOT EXISTS videos_tags_status AFTER UPDATE OF status ON videos
WHEN OLD.status IS NOT NEW.status AND OLD.raw_metadata_json IS NEW.raw_metadata_json BEGIN
    UPDATE imported_video_tags SET status=NEW.status WHERE video_id=NEW.id;
END;

CREATE TABLE IF NOT EXISTS saved_views (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    viewer TEXT NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE,
    filters_json TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    updated_at TEXT NOT NULL,
    UNIQUE (viewer, name)
);

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_videos (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (collection_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_collection_videos_video ON collection_videos(video_id);
CREATE INDEX IF NOT EXISTS idx_source_videos_video ON source_videos(video_id);

CREATE TABLE IF NOT EXISTS jobs (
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

CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_history ON jobs(status, finished_at DESC, id);

CREATE TABLE IF NOT EXISTS viewer_layouts (
    viewer TEXT PRIMARY KEY,
    layout_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_migrations(version) VALUES (1);

-- An explicit, read-only media check records findings from its last complete run.
-- Store catalog IDs only. Replacing a file or removing a title discards its result.
CREATE TABLE IF NOT EXISTS file_check (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    completed_at TEXT NOT NULL,
    checked INTEGER NOT NULL,
    compared INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS file_issues (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    issue TEXT NOT NULL CHECK (issue IN ('unavailable', 'empty', 'changed', 'duplicate')),
    match_id INTEGER,
    bytes INTEGER NOT NULL CHECK (bytes >= 0)
);
CREATE INDEX IF NOT EXISTS idx_file_issues_match ON file_issues(match_id, video_id);
CREATE TRIGGER IF NOT EXISTS invalidate_file_issues
AFTER UPDATE OF file_path, file_size_bytes, status ON videos
WHEN OLD.file_path IS NOT NEW.file_path OR OLD.file_size_bytes IS NOT NEW.file_size_bytes
     OR OLD.status IS NOT NEW.status
BEGIN
    DELETE FROM file_issues WHERE video_id = NEW.id;
END;

-- A scan can reuse the bounded FFprobe result when the physical file is unchanged.
CREATE TABLE IF NOT EXISTS media_inspections (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    signature TEXT NOT NULL,
    fields TEXT NOT NULL,
    art_index INTEGER
);
CREATE TABLE IF NOT EXISTS album_tracks (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    album_id TEXT NOT NULL,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    disc INTEGER NOT NULL,
    track INTEGER
);
CREATE INDEX IF NOT EXISTS idx_album_tracks_order
    ON album_tracks(album_id, disc, track, video_id);
CREATE TRIGGER IF NOT EXISTS invalidate_music
AFTER UPDATE OF file_path, status ON videos
WHEN OLD.file_path IS NOT NEW.file_path OR NEW.status='ignored'
BEGIN
    DELETE FROM media_inspections WHERE video_id=NEW.id;
    DELETE FROM album_tracks WHERE video_id=NEW.id;
END;

-- The active assignment may be an override or an explicit standalone title.
-- Keep the last automatic match so it can be restored without another scan.
CREATE TABLE IF NOT EXISTS video_episodes (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    series_id TEXT,
    title TEXT,
    season INTEGER CHECK (season BETWEEN 0 AND 9999),
    number INTEGER CHECK (number BETWEEN 1 AND 99999),
    detected_json TEXT,
    edited INTEGER NOT NULL DEFAULT 0 CHECK (edited IN (0,1))
);
CREATE INDEX IF NOT EXISTS idx_video_episode_order
    ON video_episodes(series_id, season, number, video_id);
CREATE TRIGGER IF NOT EXISTS invalidate_episode
AFTER UPDATE OF file_path, status ON videos
WHEN OLD.file_path IS NOT NEW.file_path OR NEW.status='ignored'
BEGIN
    DELETE FROM video_episodes WHERE video_id=NEW.id AND (edited=0 OR NEW.status='ignored');
    UPDATE video_episodes SET detected_json=NULL WHERE video_id=NEW.id;
END;
