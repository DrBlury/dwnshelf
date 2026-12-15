# Show Dwnshelf

[![Overview with Quiet Morning at Lake Vela](./screenshots/overview-midnight.jpg)](./screenshots/overview-midnight.jpg)

## Pick a presentation

| For | Run | What to open |
| --- | --- | --- |
| Docker-only demo | `task demo:docker` or the [Compose command](../README.md#try-the-demo) | [Local preview](http://127.0.0.1:18635) |
| Hands-on demo | `task demo` | [http://127.0.0.1:18635](http://127.0.0.1:18635) on the presenting computer |
| A walkthrough to send | `task guide` | `dist/Dwnshelf-Showcase.html` in a browser |
| A meeting, screen share or messaging app | `task showcase` | `dist/Dwnshelf-Tour.mp4` in a video player |
| Documentation | `task screenshots` | [The screenshot gallery](./screenshots/) |

The ZIP at `dist/Dwnshelf-Preview.zip` contains only the HTML tour and MP4,
so you can send both at once. Unzip it before opening the walkthrough.

The HTML file contains the whole 35-screen walkthrough. It works offline,
including the highlighted controls, arrow keys, swipes and image zoom. The
walkthrough uses captured screens. To change the catalog or play whole tracks,
use the hands-on demo. The 90-second video includes on-screen explanations, chapter
markers and music. It also works muted.

`task showcase` makes all three shareable outputs in one run. Each capture
starts a fresh server on an available loopback port and closes it afterward.
The tasks replace the corresponding generated outputs. No running instance,
server login, real source or external artwork service is needed.

## Run locally

With Docker Compose you can use the [one-command demo](../README.md#try-the-demo).
It builds the application image, mounts only the demo generator and fictional
artwork read-only, and creates the catalog and media in memory. It binds to
loopback. Set `DWNSHELF_DEMO_PORT` to an available port if needed. The
container is removed on exit. To remove the unused Compose network afterward,
run `docker compose --env-file /dev/null -f compose.demo.yaml down`.

For the Python demo or to generate the shareable files, use the following
setup. From the repository root, install Python 3.11+, a current Node.js with npm,
[go-task](https://taskfile.dev/), and FFmpeg with `ffprobe`, `libx264`, AAC,
FLAC and WebP support.

```sh
task setup
task demo
```

For the walkthrough and movie, run `task guide` or `task showcase` in the
same environment. Without go-task, use the commands in
[Taskfile.yml](../Taskfile.yml). The demo entry point is
`.venv/bin/python scripts/create-demo-catalog.py --serve`. The gallery entry
point is `node scripts/capture-showcase.cjs`, optionally with `--guide` or
`--tour`. If using a custom `PLAYWRIGHT_BROWSERS_PATH`, keep it the same for
the Chromium installation and capture.

The server builds 12 playable video postcards and three FLAC tracks with
synthesized scores, sidecars and original artwork. It seeds three series, five albums, collections,
shelves, playback positions, bookmarks, sample jobs and a subscription inbox.
The worker stays paused. You can try editing, playing, searching and checking
files. Queued downloads and scans will wait. Press Ctrl+C and run `task demo`
again to reset everything. To avoid a port conflict, pass `--port 0` to the
Python entry point and open the URL it prints.

## A two-minute live walkthrough

1. **Start on Overview.** Open the details for *Quiet Morning at Lake Vela*,
   press Play, and choose a chapter. Open the captions panel. Select a line
   in the transcript to jump to that moment.
2. **Remember the moment.** Press `B` and name the bookmark. Minimize with
   `I` and browse while the track continues. Show **History → Bookmarks**.
3. **Make a program.** Open **Collections → Blue hour**. Arrange the harbor
   title first, choose **Done**, then show how the cover and play order changed.
4. **Show an automatic shelf.** Press `/` and search for `coast`. Open
   *On the coast* and show the tag filter. A new matching item will appear
   on that shelf the next time it loads.
5. **Resume a series.** Open **Library → Series → The Scenic Route**.
   Choose season one to resume *Coastal Rail in Spring*. Return to Overview
   to find the next episode of *Postcards on Paper*.
6. **Switch to sound.** Open **Library → Albums → Waterlines**. Press
   **Play album** to hear *Below the Surface*. Jump to the next track to
   show the listening layout and the saved track order.
7. **Finish with management.** Open **New videos** to review incoming
   titles, then **Library → Library tools → File check**. Run a read-only
   check. Return to **Overview** to customize the shelves.
8. **Try the big screen.** Select the TV icon in Overview or open
   [TV mode](http://127.0.0.1:18635/#tv). Change shelves with ↑ and ↓,
   choose a title with ← and →, and press Enter to play. Press Esc to
   go back.

## Capture gallery

Desktop captures use 1440 × 900. Phone captures use 390 × 844. Select any
image to see it at full size.

| Watch | Organize | Manage |
| --- | --- | --- |
| [![Title details](./screenshots/details-midnight.jpg)](./screenshots/details-midnight.jpg) | [![Library in Daylight](./screenshots/library-daylight.jpg)](./screenshots/library-daylight.jpg) | [![Subscription sources](./screenshots/sources-midnight.jpg)](./screenshots/sources-midnight.jpg) |
| [![Player and chapters](./screenshots/player-midnight.jpg)](./screenshots/player-midnight.jpg) | [![Collections and shelves](./screenshots/collections-midnight.jpg)](./screenshots/collections-midnight.jpg) | [![New videos](./screenshots/inbox-midnight.jpg)](./screenshots/inbox-midnight.jpg) |
| [![Mini player](./screenshots/mini-player-midnight.jpg)](./screenshots/mini-player-midnight.jpg) | [![Ordered collection](./screenshots/collection-midnight.jpg)](./screenshots/collection-midnight.jpg) | [![Transfer history](./screenshots/activity-midnight.jpg)](./screenshots/activity-midnight.jpg) |
| [![Audio player](./screenshots/audio-midnight.jpg)](./screenshots/audio-midnight.jpg) | [![Global search](./screenshots/search-midnight.jpg)](./screenshots/search-midnight.jpg) | [![Library report](./screenshots/library-tools-midnight.jpg)](./screenshots/library-tools-midnight.jpg) |
| [![Saved bookmarks](./screenshots/bookmarks-midnight.jpg)](./screenshots/bookmarks-midnight.jpg) | [![Customize Overview](./screenshots/customize-midnight.jpg)](./screenshots/customize-midnight.jpg) | [![File check](./screenshots/file-check-midnight.jpg)](./screenshots/file-check-midnight.jpg) |

[Series](./screenshots/series-midnight.jpg) ·
[The Scenic Route](./screenshots/show-midnight.jpg) ·
[Season one](./screenshots/season-midnight.jpg) ·
[Albums](./screenshots/albums-midnight.jpg) ·
[Waterlines track list](./screenshots/album-midnight.jpg) ·
[TV mode](./screenshots/tv-midnight.jpg) ·
[Resume in TV mode](./screenshots/tv-rail-midnight.jpg) ·
[Appearance](./screenshots/appearance-daylight.jpg) ·
[Fictional sign-in](./screenshots/oidc-login-daylight.jpg) ·
[Artwork and generation prompts](./demo-assets/ARTWORK.md)

<p align="center">
  <img src="./screenshots/mobile-overview-midnight.jpg" width="30%" alt="Mobile Overview">
  <img src="./screenshots/mobile-library-daylight.jpg" width="30%" alt="Mobile Library">
  <img src="./screenshots/mobile-player-midnight.jpg" width="30%" alt="Mobile player">
</p>

## Reproducibility and privacy

- The capture script starts only its own disposable catalog. It blocks
  requests to other origins, checks the visible images, waits for toasts
  and fails on page errors or horizontal overflow. The login page uses
  local rendering with a fictional provider. No sign-in flow is started.
- Before sharing, look through the gallery, check the video with and without
  sound, and try the HTML file offline. Check for clipped controls, personal
  details, real hostnames or account information. Share only the generated
  files you want recipients to have.
- For a persistent **test** fixture, run the following command with fresh
  directories. The generator rejects an existing database or non-empty media
  directory. Keep the fixture separate from the server you use day to day.

```sh
demo_root="$(mktemp -d)"
.venv/bin/python scripts/create-demo-catalog.py \
  --data-dir "$demo_root/data" --library-dir "$demo_root/library"
```
