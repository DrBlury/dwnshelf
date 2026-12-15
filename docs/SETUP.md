# Run Dwnshelf

[Overview](../README.md) · [Storage](#storage-and-permissions) · [Sign-in](#sign-in-and-network-access) · [Backups](#backups-and-upgrades) · [Development](#local-development)

If you just want to explore, [try the disposable demo](../README.md#try-the-demo). The following steps create a persistent library.

## Storage and permissions

Use Docker Compose from the repository root. Start in an empty location or point the library at a small selection of backed-up files for the first scan.

```sh
mkdir -p data library imports
cp -n .env.example .env
chmod 600 .env
id -u
id -g
```

Edit `.env` before starting the container. On a Linux host, the final two commands show your numeric user and group IDs. Set `PUID` and `PGID` to a non-root identity with the access described below. Defaults are `1000` and `1000`. Host paths can be absolute or relative to the Compose project.

| Host setting | Default | Container | Access |
| --- | --- | --- | --- |
| `DWNSHELF_DATA_PATH` | `./data` | `/data` | Read and write the catalog, session files and derived caches |
| `DWNSHELF_LIBRARY_PATH` | `./library` | `/library` | Scan and stream originals, save downloads and carry out reviewed file changes |
| `YTDL_SUB_CONFIG_PATH` | `./imports` | `/imports` | Read optional subscription YAML |
| `YTDL_SUB_COOKIE_PATH` | Empty | `/cookies/cookie.txt` | Read an optional private cookie file |

Keep the catalog and caches outside the library. Use a fast local disk for `/data` and allow enough space for derived files. Give the service access only to the folders you intend it to manage. For a read-only archive, mark the library mount `:ro` in Compose. Operations that write or delete library files then fail.

```sh
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8080/api/health
```

Open the [local app](http://127.0.0.1:8080). The first scan reads file metadata and nearby sidecars. Its progress appears in **Activity**. Scan again after moving files. To postpone the first scan, set `DWNSHELF_SCAN_ON_START=false`. To pause background jobs, set `DWNSHELF_WORKER_ENABLED=false`. Apply changes with `docker compose up -d`.

To stop, use `docker compose down`. Your bind-mounted files stay in place. If startup fails, check `docker compose logs --tail=80 dwnshelf` locally. Logs may contain private paths or URLs.

## Sign-in and network access

The standard Compose file publishes `127.0.0.1:8080`. The host address and port are configurable through `DWNSHELF_BIND` and `DWNSHELF_PORT`. A blank issuer disables login. Anyone who can reach that instance can manage the shared library.

For access from other devices, put an HTTPS reverse proxy in front of the service and enable OpenID Connect. Keep the application port private. Register a confidential web client with your identity provider, using the exact public URL ending in `/auth/callback`. Allow the authorization code flow with S256 PKCE.

Set the following in the private `.env`. Replace the example hostnames, account and client ID. Generate the session key locally with `openssl rand -hex 32`. Supply it as `DWNSHELF_AUTH_SESSION_SECRET` and set `DWNSHELF_OIDC_CLIENT_SECRET` to the secret from the provider. Both values are intentionally blank below.

```dotenv
DWNSHELF_OIDC_ISSUER_URL=https://identity.example
DWNSHELF_OIDC_CLIENT_ID=library-example
DWNSHELF_OIDC_CLIENT_SECRET=
DWNSHELF_OIDC_REDIRECT_URI=https://library.example/auth/callback
DWNSHELF_OIDC_PROVIDER_NAME=Organization
DWNSHELF_OIDC_ALLOWED_EMAILS=viewer@example.com
DWNSHELF_OIDC_ALLOWED_DOMAINS=
DWNSHELF_OIDC_ALLOW_ALL_USERS=false
DWNSHELF_AUTH_SESSION_SECRET=
DWNSHELF_AUTH_COOKIE_SECURE=true
DWNSHELF_TRUSTED_HOSTS=localhost,127.0.0.1,library.example
```

- Preserve the public `Host` header and forward `X-Forwarded-Proto`. Set `FORWARDED_ALLOW_IPS` to the proxy address or a tightly scoped proxy network. The default trusts loopback only.
- Keep `127.0.0.1` in the trusted host list for the container health check. Restrict direct access at the network layer too.
- Use verified email addresses or domains for admission. Enabling `DWNSHELF_OIDC_ALLOW_ALL_USERS` admits everyone accepted by the issuer. Every admitted account can manage shared files.
- Session cookies are signed and default to eight hours. Logout clears the application session. The provider may keep its own session active.
- Use [site identity settings](./BRAND.md#hosting-customization) to change the title, logo, accent or default theme.

See [privacy and access](./PRIVACY.md) for what each viewer controls and [source profiles](./SOURCES.md) for imports and optional adapters.

## Backups and upgrades

Keep separate backups of your original library, private settings and catalog. The catalog uses SQLite WAL mode. For a live snapshot, use the SQLite backup API. The following example creates a timestamped backup in the data directory and verifies its integrity.

```sh
docker compose exec -T dwnshelf python - <<'PY'
import os
import sqlite3
from datetime import UTC, datetime
from dwnshelf.config import Config

config = Config.from_env()
source = config.database_path
target = config.data_dir / datetime.now(UTC).strftime("catalog-%Y%m%d-%H%M%S-%f.sqlite3")
os.umask(0o077)
with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as db, sqlite3.connect(target) as copy:
    db.backup(copy)
    if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("Backup integrity check failed")
print(target.name)
PY
```

Move the verified snapshot to a separate private location. Keep a copy of the previous image until you have tested the upgrade. Stop the service before restoring files. Restore to a clean data directory to avoid mixing a backup with a newer WAL or shared-memory file.

### Existing catalogs

Dwnshelf uses `/data/dwnshelf.sqlite3` by default. To upgrade a different filename, point `DWNSHELF_DATABASE` at the correct **container path** under `/data`. Test with a backup first and keep only one running service per catalog. Startup migrates the schema in place, including existing source collection links and pending work. Configure the relevant private source profiles before resuming subscriptions.

### Updating an existing NAS container

The optional `scripts/deploy-nas.sh` updates a running installation with the standard container paths and database filename. It checks a clean Git revision, runs `task check`, verifies the mounts and takes a backup before replacing the container. It attempts to restore the previous database and container if the replacement fails. Read the script and confirm that the previous container matches its assumptions before running it.

Pass the actual paths and connection details in the shell environment. The sample values below are placeholders. The script expects all four host mount sources to exist.

```sh
NAS_HOST=storage.example.invalid NAS_USER=operator \
NAS_SSH_KEY=/path/to/private-key \
NAS_DATA_PATH=/srv/dwnshelf/data NAS_LIBRARY_PATH=/srv/dwnshelf/library \
NAS_IMPORT_PATH=/srv/dwnshelf/imports NAS_COOKIE_PATH=/srv/dwnshelf/cookies.txt \
./scripts/deploy-nas.sh
```

## Performance and cache controls

Disk capacity is refreshed outside the request path, while generated
thumbnails and eight-frame hover previews live in bounded data-directory
caches. **Settings → Derived caches** shows current use and can trim both
caches without touching media or catalog entries. Terminal job history is also
age/count bounded.

Change these defaults in your private `.env` file.

```dotenv
DWNSHELF_THUMBNAIL_CACHE_MAX_BYTES=4294967296
DWNSHELF_PREVIEW_CACHE_MAX_BYTES=8589934592
DWNSHELF_PLAYBACK_CACHE_MAX_BYTES=4294967296
DWNSHELF_CACHE_MAINTENANCE_SECONDS=900
DWNSHELF_PREVIEW_WAIT_SECONDS=3
DWNSHELF_JOB_HISTORY_DAYS=90
DWNSHELF_JOB_HISTORY_LIMIT=10000
```

Browser copies have their own 4 GiB cache and a separate clear action in
**Settings**. Set `DWNSHELF_PLAYBACK_CACHE_MAX_BYTES=0` to disable new
copies. A single FFmpeg conversion can run at a time, even with downloads
paused. Output is MP4 with up to 720p H.264 video and the first audio track
in AAC where present. Allow space and time for a complete copy. Conversion
can fail for unreadable media, unsupported codecs or insufficient capacity.
While a copy plays, Dwnshelf can still read embedded subtitles and alternate
audio languages from the original. Audio timing changes and languages the
browser cannot switch to directly use a separate on-demand FFmpeg stream.
Clearing this cache preserves the source files and selected covers.

Request and subprocess safety limits are configurable as well.

```dotenv
DWNSHELF_MAX_REQUEST_BODY_BYTES=6291456
DWNSHELF_DOWNLOAD_STALL_SECONDS=900
```

## Local development

Use Python 3.11 or newer, a current Node.js, `ffmpeg` and `ffprobe`.
The Python setup installs `yt-dlp`. When upgrading an existing checkout, reinstall the local package and its development dependencies. Browser tests use pinned Playwright and an isolated catalog.
Install dependencies with `npm ci` and `npx playwright install chromium`.
Run them with `npm test`.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
DWNSHELF_WORKER_ENABLED=false DWNSHELF_SCAN_ON_START=false \
  uvicorn dwnshelf.main:create_app --factory --reload --host 127.0.0.1 --port 8080
```

Alternatively, install [go-task](https://taskfile.dev/) and use the project commands.

```sh
task setup       # install development dependencies
task check       # Python, JavaScript, shell syntax, pytest, and Chromium regressions
task demo        # playable sample collection, temporary storage, loopback only
task demo:docker # same sample library with Docker Compose
task showcase    # gallery, offline walkthrough and MP4 in dist/
task dev         # run locally with background work disabled
task docker:up   # build and start the Compose service
```

For the additional browser engines, run `npx playwright install firefox webkit`,
then `task test:firefox` and `task test:webkit`. On macOS, use the normal
login HOME and existing default keychain for WebKit. Each test opens a
fresh browser context. The tests use packaged, fictional media. Live
downloads, external identity providers and NAS deployments are separate checks.

For the demo catalog and the gallery, see the [presentation guide](./SCREENSHOTS.md).
