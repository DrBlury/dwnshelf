# Architecture

## Request and identity boundary

Site identity is server-owned configuration injected as JSON into the otherwise static interface. The browser applies the configured name, logo, accent, and default theme before the main stylesheet renders, which avoids a theme flash while keeping host customization out of application data.

OpenID Connect is optional. When configured, a signed, HTTP-only, SameSite=Lax session sits in front of every application and API route except the login/callback path, static assets, and health check. Authorization uses provider discovery, the authorization-code flow, and S256 PKCE. The callback reduces provider claims to a sanitized local identity and does not persist OAuth access or ID tokens. Account/domain admission is fail-closed unless the operator explicitly enables all provider users.

The request boundary caps declared and streamed bodies and rejects cross-site
state-changing browser requests in both trusted-LAN and authenticated modes.
Signed sessions have an absolute expiry and are invalidated when the issuer,
client, admission rules, or lifetime changes.
API serialization deliberately omits raw extractor/source metadata, job
payloads, and filesystem paths. Protected thumbnails and previews must
revalidate privately; trusted-LAN mode can use immutable public caching.

## Data flow

1. A URL becomes a durable `discover_url` job.
2. `yt-dlp --flat-playlist --dump-single-json` identifies the source and its entries without downloading media.
3. The service upserts the creator, source, videos, and source-to-video memberships in one SQLite catalog.
4. Existing `available` matches are skipped. With automatic downloading enabled, missing entries become `download_video` jobs. Otherwise, the operator can select items in the subscription inbox. Bulk queueing validates the full selection and skips active jobs in one transaction.
5. yt-dlp writes media and sidecars into the creator directory; the completed path is committed back to SQLite.
6. The player resolves that path inside the configured root and serves the ordinary file with HTTP range support.
7. Library repair uses `ffprobe` for durations and `ffmpeg` for thumbnail generation. Automatically generated thumbnails live on disk. A manually selected cover is stored separately so the previous artwork stays available.
8. A sustained hover requests eight evenly spaced preview frames one at a time. The service confines the media path, bounds concurrent `ffmpeg` work, and stores the derived JPEGs under the data directory's SSD-friendly `preview-cache`; media deletion removes those cached frames too. Both derived caches have size limits, approximate access-time refresh, oldest-first eviction, status visibility, and an operator trim action.

## Identity and no-redownload strategy

Matching is ordered from strongest to weakest:

1. Extractor + media ID from `.info.json` or `[media-id]` in the filename.
2. Exact resolved file path.
3. Normalized creator slug + normalized title for legacy files.
4. the catalog's availability state and yt-dlp's resumable, no-overwrite file handling as duplicate guards.

The scanner is deliberately idempotent. It only catalogs files and never renames, moves, or deletes them. Source removal or disabling does not remove media.

For a single title or selection, the UI calls `POST /api/videos/delete-preview`.
It receives sizes, related file counts, missing-file flags and a review digest.
The UI sends this digest with the selection to `POST /api/videos/bulk-delete`.
Clients that omit it confirm the current selection on submission. All paths
through the API bind the worker to a snapshot taken before queueing.

`cleanup.py` matches only recognized metadata, description, thumbnail and
subtitle filenames to their media owners. It preserves ambiguous sidecars,
folder covers and unrelated files. The worker verifies catalog and file
identities at execution, checks the approved names through an open parent
directory and never adds new files to the approved set. It marks removed
titles `ignored` so refreshed sources skip them.

Creator deletion extends the same path with an identity-level exclusion. Its preview captures active-video, available-file, and directly owned source counts. Confirmation is rejected if those counts drift. After file cleanup, the service removes the creator's direct sources, cancels its queued source/video jobs, marks every remaining catalog entry ignored, and retains the creator plus `creator_accounts` as an excluded tombstone. Entries from that channel found through other playlists therefore resolve to the same identity and enter the catalog as ignored. A later explicit add of the channel URL clears the exclusion for new entries.

## Main tables

The catalog upgrade adds a nullable `videos.display_title` and refreshes the
search triggers. The full-text index includes the original and display titles.
File reconciliation and identity matching keep using the source title.

Shared collections and personal playback use separate tables.

- `collections` and `collection_videos` hold names, descriptions and ordered links.
  Deleting a collection cascades only to its links. Bulk additions validate
  all requested videos in the same transaction. The overview and collection
  pages show counts, known running times, and up to three thumbnail references.
- `playback` holds the most recent position, browser-reported duration, watched
  flag, and timestamp for each viewer and video. The server derives the viewer
  key from the signed session's OIDC issuer and subject, or uses `local` when
  authentication is disabled. Clients cannot select another viewer's key.
  The player checkpoints every ten seconds and on pause or exit. Finishing
  marks a video watched. Clearing progress removes the playback row.

The other catalog tables support discovery, playback, and background work.

- `creators`: canonical creator identity, display name, and filesystem slug.
- `creator_accounts`: platform identities linked to a canonical creator; merged channel IDs continue to resolve to the kept creator.
- `sources`: channel, playlist, or single-video subscriptions.
- `videos`: metadata, identity, state, duration, thumbnail/media/sidecar paths, and file size. It never contains video BLOBs.
- `source_videos`: many-to-many membership with playlist position.
- `jobs`: restart-safe work queue.
- `settings`: operator-controlled download and refresh preferences.

## Catalog upgrades and playback

`Database.initialize` runs at startup. The schema and migration checks work
for a fresh database and for an existing catalog. Back up the database with
SQLite's backup API before an upgrade and retain the previous application
image for rollback. Original media and full sidecars live in the filesystem.

| Migration | Purpose |
| --- | --- |
| 14 | Display titles, search index refresh, collections, and viewer playback |
| 15 | Viewer `watch_later`, `bookmarks` and `saved_views`, shared `video_notes` and `video_labels` |
| 16 | Collection descriptions and ordering, manual `video_posters`, and indexed `imported_video_tags` with availability triggers |
| 17 | Viewer-specific `viewer_layouts` with shelf order and visibility |
| 18 | Indexed, generated `media_format` values from an allowlist of file extensions |
| 19 | Last completed `file_check` and `file_issues` with invalidation when the catalog path, size or status changes |
| 20 | Local media inspection cache and ordered `album_tracks` for scanned and downloaded releases |
| 21 | Shared episode assignments and the latest automatic match in `video_episodes` |
| 22 | Neutral source categories, plugin ownership and queued discovery settings |
| 23 | Per-viewer audio and subtitle selections, offsets and styling in `track_preferences` |
| 24 | Per-viewer `music_likes`, `music_playlists` and ordered `music_playlist_tracks` |
| 25 | Shared corrections to artist and album fields in `music_overrides` |
| 26 | Per-viewer listening queue and position in `music_resume` |

`catalog_api.py` validates filters and selections. `Catalog` applies viewer
scope on reads and writes. The signed-in identity selects personal data,
while the catalog, favorites, metadata, source settings and file operations
are shared with everyone admitted to the server. Without OIDC, there is one
shared `local` viewer. Viewer identifiers are never accepted as query or body
parameters.

- `GET /api/home` includes only the viewer's visible shelves and the data
  needed to distinguish an empty catalog. A saved shelf stores a validated
  filter set. Each read evaluates it against the current catalog. Each viewer
  may save 100 shelves and pin five. Ordered collections store explicit
  memberships and use the first available title for their lead artwork.
- `GET /api/search` combines title search with matched creators, tags,
  collections, and the viewer's shelves and bookmarks. The details endpoint
  exposes a curated synopsis, tags, chapters, membership and related titles.
  A summary is an explicit catalog edit. Raw extractor descriptions stay
  private. Camera-frame covers are versioned JPEGs up to 1 MiB per title in
  `video_posters`. Removing a custom cover restores the original artwork.
- The player keeps the same video element in full and docked layouts. A play
  session owns the queue, caption requests and progress updates. The queue
  can be saved as an ordered shared collection. A link such as
  `/videos/12?t=34.5` carries a position and passes through the usual access
  checks. Bookmarks persist their label and position in milliseconds.
- `subtitles.py` finds up to 32 regular same-stem VTT, SRT, ASS or SSA files
  of at most 4 MiB each inside the library. `track_api.py` combines these
  with embedded tracks from a bounded FFprobe inspection keyed by the
  original file identity. FFmpeg converts selected text streams to WebVTT
  on demand. Bitmap tracks are flagged as unsupported. Sidecar discovery
  still works if inspection fails.
- The player can display two subtitle tracks. It applies millisecond
  offsets to original cue times for display, search and seeking.
  With custom styling, the player draws active WebVTT cues in an HTML
  layer. Each line's position is a percentage of the free space in the
  frame. Enabling pinyin loads the bundled MIT-licensed `pinyin-pro` 3.29.5
  dictionary on demand for local ruby annotations.
- The track list with `include_audio=true` includes the viewer's saved
  settings and a scope derived from the viewer and original file identity.
  `PUT /api/videos/{id}/track-preferences` checks this scope and saves
  track keys, offsets and appearance independently of watch progress.
  Replacing the original invalidates those settings. Up to 16 local
  subtitles per video stay in IndexedDB under the same scope. The server
  receives random track IDs without file names or text. The player revokes
  temporary blob URLs on title change.
- The player prefers native audio selection. When this is unavailable or
  timing changes, an audio element follows the video's transport and
  plays a stereo MP3 stream from the selected original track. Web Audio
  silences the video's own output while preserving mute and volume controls.
  Each server process allows four concurrent audio streams and two embedded
  subtitle extractions. Neither writes to the playback cache.
- Chapter markers are extracted from metadata during scanning or
  download. File extension filters are separate from probing the actual codecs.

## Series and episode order

`episodes.py` recognizes explicit series and episode fields or a delimited
`S01E02` code in a title or filename. Bare season folders are insufficient.
The scanner checks directory names only within the configured library.
The shared series ID is derived from the normalized, case-insensitive name.
Each video can have one current assignment. Scans update the detected match
even when an operator has overridden it or marked the title standalone.
`PUT /api/videos/{id}/episode` can restore the latest match without probing
the file again. Ignoring the video removes its episode data.

`GET /api/series` returns the show grid or a paginated list of episodes.
Episodes sort by season, episode and catalog ID, followed by specials.
The suggested position is the latest unfinished episode for that viewer,
then the earliest unwatched episode, then the first for a rewatch.
A season filter scopes the recommendation. A title search only filters the
displayed rows. Starting from a result asks for the following episodes in
the same scope. The web queue loads up to 500 at a time. TV mode loads
36 tiles per page and opens the page with the recommended episode.
The Overview query starts with viewer history and skips series that already
have unfinished playback or have no more regular episodes.

## Local media and album order

For local files, `media_tags.py` asks FFprobe for a small list of tags, stream
types, duration and chapter markers. A complete downloader sidecar with
artwork can skip the probe. For partial sidecars, supplied fields win.
Probes run with local formats only, a time limit and a 1 MiB output cap.
The scanner reuses stored fields when device, inode, length, modification and
change times match. A path change or removal invalidates the inspection.

Album identity uses normalized, case-insensitive album artist and title.
Tracks sort by disc, numeric track and display name. Missing track numbers
follow numbered tracks on each disc. `/api/albums` paginates albums or the
selected track list with the current viewer's playback and saved state.

The thumbnail route tries chosen frames, local artwork and embedded art
before falling back to a video still or a waveform of up to 24 seconds of
audio. This last result is cached separately so a preview does not suppress
an explicit request to generate a persistent thumbnail. Automatic images
use the shared two-process preview limit and never modify the original.

## Music library

`music.py` groups available audio by artist and release and includes songs without
album tags. Queries for recent plays, likes and playlists use the current
viewer. `music_lists.py` stores playlist order and applies edits transactionally.
Corrections take precedence in Music until reset. Scans continue to update
the underlying tags. Display titles are shared with Library.

`music_import.py` accepts audio in 1 MiB chunks with a 512 MiB limit per file.
It stages partial transfers inside `Music Imports/.dwnshelf-uploads` under the library root,
checks the viewer and offset on each write, and cleans up old transfers on a
subsequent import after 24 hours. Before publishing, it probes the audio and
compares the bytes of same-size candidates. The importer adds complete files
to `Music Imports` and indexes them immediately, including when the download
worker is paused. It uses a dedicated folder and a same-share rename when
hard links are unavailable. Run one application process to serialize writes.

The music bar and expanded player share one media element. Playback across
pages requests the filtered song order once from `/api/music/order` and
resolves metadata in batches of 500 via `/api/music/resolve`. This preserves
the order even when recently played tracks change while the queue loads.

`music_resume.py` stores the most recent audio queue for each viewer. A new
order replaces the ID list, capped at 50,000 entries around the current song.
Periodic position updates and dismissal use a revision check so an old tab
cannot move or clear a newer queue. Resume requires a user action, skips
unavailable songs and restores the saved sequence, including repeats. For
a restored shuffle, that sequence becomes the baseline for further edits.

## Browser copies and read-only file checks

`BrowserCopies` and `FileReview` run on explicit requests independently of the
source worker. Use a single application process for these in-memory limits.
They can run while downloads are paused. An interrupted conversion or check
does not resume on restart.

- `POST /api/videos/{id}/browser-copy` starts one FFmpeg process at a time.
  It writes a temporary MP4 with up to 720p H.264 and the first audio stream
  encoded as AAC when present. A copy becomes available for range requests
  after validation with FFprobe and a recheck of source identity. The cache
  key changes when the source changes. The default total budget is 4 GiB
  under `data/playback-cache` and the space calculation reserves 256 MiB of
  free storage. Setting `DWNSHELF_PLAYBACK_CACHE_MAX_BYTES=0` prevents new
  conversions. Clear the copies from Settings to recover space. Originals
  remain accessible through the original stream route.
- `POST /api/library/file-check` starts one cancellable pass over available
  titles. A size mismatch, empty file or inaccessible path needs attention.
  Same-size candidates are compared by SHA-256 in chunks, checking their
  identity before and after the read. Hard links count once. Only the last
  completed report and affected catalog IDs are saved. A report is a snapshot.
  It grants no deletion permission. Reviewed cleanup is a separate operation.

## Reproducible product preview

`scripts/create-demo-catalog.py --serve` binds to loopback with a temporary
database, fictional media, trusted local hostnames and the worker paused.
The Playwright capture script starts its own instance on an ephemeral port,
rejects off-origin requests and writes to a staging directory. The offline
guide embeds the captures in one file. The movie composes the same screens,
recorded playback samples and locally generated audio with FFmpeg.
See the [presentation guide](./SCREENSHOTS.md).

## Plugin boundary

Bundled plugins are discovered from `dwnshelf.plugins.bundled` at startup. Adapter plugins receive only a small `PluginContext` and are registered with `YtDlpClient`; the client does not import site implementations. Collection plugins publish a neutral UI manifest and own sources through `sources.plugin_id`. This keeps optional source behavior out of the core API and web navigation while allowing existing source rows to migrate without losing membership or job history.

Plugins can also declare direct-download metadata keys. The worker asks the registry whether an adapter-produced URL is trusted for that capability instead of keeping provider checks in the download lifecycle.

## Deployment boundary

The container needs read/write access to the media library and data directory. The ytdl-sub config directory is read-only. No Docker socket or privileged access is needed. Source synchronization is cooperative and single-worker by design, avoiding concurrent SQLite writers and excessive source traffic.

Trusted-LAN mode remains available by leaving the OIDC issuer unset. Any instance reachable outside that boundary should enable OIDC, HTTPS-only session cookies, and an explicit trusted-host list at minimum. TLS termination may live at a reverse proxy, but the registered callback URI must exactly match the externally visible HTTPS URL. The container drops all Linux capabilities and forbids privilege escalation. Because yt-dlp can follow redirects after URL preflight, the host should also block private, link-local, and cloud-metadata destinations at the egress firewall. See the [privacy and access guide](./PRIVACY.md) for the remaining limits.
