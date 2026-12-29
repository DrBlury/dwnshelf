# Privacy and access

[Server setup](./SETUP.md) · [Source profiles](./SOURCES.md) · [Architecture](./ARCHITECTURE.md)

## Who can do what

Dwnshelf is designed for a small group of trusted people. The local installation has a single shared viewer until you [enable sign-in](./SETUP.md#sign-in-and-network-access). Sign-in separates personal activity, but everyone admitted can still change the shared catalog, queue downloads and delete files.

| Scope | Examples |
| --- | --- |
| Per signed-in viewer | Resume points, watch and listening history, liked songs, playlists, last listening queue, per-video audio and subtitle settings, Watch later, bookmarks, saved filters and home layout |
| Shared library | Files including music uploads, sources, downloads, collections, favorites, tags, descriptions, artwork, episode and song corrections and server settings |
| This browser | Theme choice, playback speed, subtitle defaults and locally added subtitle files |

The app stores viewer associations using an identity derived from the issuer and subject. A signed session cookie contains a limited profile. The app drops access and identity tokens after sign-in. Keep the session secret and browser cookies private.

## What stays on disk

**Add subtitle files** saves a copy in this browser for the current video and viewing profile. The server receives a random identifier for each file. The file names and subtitle text stay on this device. Choose **Forget local files for this video** to remove those copies. Pinyin is generated in the browser using a dictionary bundled with Dwnshelf.

- **Library** contains originals and any downloaded files, artwork, subtitles and metadata sidecars.
- **Data** contains the SQLite catalog, cached images, preview frames, browser copies and optional session files. Catalog rows and job records can include titles, source URLs and filesystem paths.
- **Configuration** includes `.env`, optional profiles, import files and credentials. Store them outside version control and restrict permissions. Backups and diagnostics need the same care.

Removing a source stops tracking it and removes its memberships. It keeps existing titles and files. Deleting files is a separate action with a review screen. A file check only reports issues. Deleting a collection keeps its titles. Clearing the derived caches keeps originals and selected covers.

## Network access

- The application can run against local folders. Adding a source can contact its host, related endpoints and remote image servers. Authentication can contact your configured identity provider. A remote logo or avatar can also cause browser requests.
- The web interface checks requests against the configured hosts and origin. The application rejects credentialed URLs and checks resolved media addresses. External tools can follow additional redirects. Restrict outbound access from the service to destinations you intend to use.
- Keep the port local unless you have arranged authentication and HTTPS. Limit request rates and upload sizes at the proxy. The health endpoint and static assets are accessible without a session.
- The optional parsers run inside the application process. Install only reviewed code. The built-in configuration accepts data, not executable plugin uploads.

## Sharing a demo

Use [the disposable preview](../README.md#try-the-demo) for screenshots, presentations and bug reports. It generates an independent catalog. The [capture tools](./SCREENSHOTS.md) start a fresh local server, reject off-origin requests and build a ZIP containing only the generated walkthrough and video.

Before sharing a log or screenshot, check for names, paths, URLs, account pictures, tokens and notification text. Keep the full data directory private.
