<h1 align="center">
  <img src="./docs/brand/banner/dwnshelf-banner.png" alt="Dwnshelf — Your library, on your terms." width="100%">
</h1>

<p align="center">
  <strong>A self-hosted library for the things you watch, listen to and save.</strong><br>
  Bring a folder, follow a creator, or start with a single link.
</p>

<p align="center">
  <a href="#try-the-demo"><strong>Try the demo</strong></a> &nbsp; · &nbsp;
  <a href="#inside-the-library">Explore the library</a> &nbsp; · &nbsp;
  <a href="#start-your-own-library">Install</a> &nbsp; · &nbsp;
  <a href="./docs/SETUP.md">Server guide</a>
</p>

[![A featured title, an unfinished episode and the Watch later shelf on the Dwnshelf home screen](./docs/screenshots/overview-midnight.jpg)](./docs/screenshots/overview-midnight.jpg)

## Try the demo

From the repository folder, run this with Docker Compose.

```sh
docker compose --env-file /dev/null -f compose.demo.yaml run --build --rm --service-ports preview
```

Open **[the sample library](http://127.0.0.1:18635)** when the server is ready. Play *Quiet Morning at Lake Vela*, save a bookmark, then open [TV mode](http://127.0.0.1:18635/#tv) and use the arrow keys to pick your next title.

The demo uses fictional titles, generated sound and original artwork. It mounts no personal library or settings, keeps downloads paused and discards changes when you stop it with `Ctrl+C`.

[Run without Docker](./docs/SCREENSHOTS.md#run-locally) &nbsp; · &nbsp; [Give a two-minute tour](./docs/SCREENSHOTS.md#a-two-minute-live-walkthrough) &nbsp; · &nbsp; [Build the offline showcase](./docs/SCREENSHOTS.md#pick-a-presentation)

## Inside the library

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="./docs/screenshots/library-daylight.jpg"><img src="./docs/screenshots/library-daylight.jpg" alt="Daylight library with a grid of covers, filters and catalog tabs"></a>
      <br><strong>Find a title</strong><br>
      Browse by creator, tag, duration or playback status. Save a filter as a shelf that updates as your library grows.
    </td>
    <td width="50%" valign="top">
      <a href="./docs/screenshots/collection-midnight.jpg"><img src="./docs/screenshots/collection-midnight.jpg" alt="An ordered collection with a custom description"></a>
      <br><strong>Make a collection</strong><br>
      Choose the cover, add a note and arrange the play order. A title can belong to several collections without duplicating its file.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <a href="./docs/screenshots/season-midnight.jpg"><img src="./docs/screenshots/season-midnight.jpg" alt="Episodes grouped into a season with progress for each title"></a>
      <br><strong>Follow a series</strong><br>
      Scan a folder for episodes, correct the occasional mismatch and go straight to the next episode from home.
    </td>
    <td valign="top">
      <a href="./docs/screenshots/album-midnight.jpg"><img src="./docs/screenshots/album-midnight.jpg" alt="The fictional album Waterlines with its ordered track list"></a>
      <br><strong>Play an album</strong><br>
      Browse artwork and track lists from embedded tags. Play in disc order, shuffle or keep listening in the mini-player.
    </td>
  </tr>
</table>

### Listen to your music

Open **Music → Add music** to import songs from your device or scan the library folder on your server. You can drop several AAC, FLAC, M4A, MP3, OGG, OPUS or WAV files at once. Each upload can be up to 512 MiB. Dwnshelf skips identical files and reads embedded artwork, artist and album tags. If a batch only partly succeeds, you can retry the failed files without sending the others again.

- **Listen now** brings together your latest plays, personal playlists and new arrivals. Open the featured album from its cover, or browse **Songs**, **Artists** and **Albums**. Select **Add to playlist** to save up to 500 matching songs across pages. While music is playing, **Add to queue** lines up the whole selection.
- **Save and organize** with the heart and **Add to playlist**. Pick songs across searches, move tracks, or save your queue as a new playlist. Removing a song from a playlist leaves the file in place.
- **Keep listening** while you browse. The bottom player has transport controls, a seek bar and a queue. Select the cover to expand it, set a sleep timer or switch between repeat off, all and one. Press `Esc` to minimize.
- **Resume listening** after closing the player, reloading or switching devices. Open Music with the same profile and tap the saved song. The queue remembers your position, playback order and repeat mode. Dismiss it with **×** to clear the saved queue.
- **Correct song info** from a song's **…** menu. Title changes also appear in Library. Artist, album and track corrections change how Music groups the song. **Restore original info** returns to the scanned tags without changing the audio file.

Uploads and song corrections affect the shared catalog. Each signed-in viewer has separate likes, playlists, listening history and a saved queue. Without sign-in, everyone uses the same local profile. Audio playback depends on your browser's codec support.

### Make a mix for the time you have

Choose **Make a mix** on Overview or in Library. Enter 1 to 240 minutes and choose from the whole library, your filtered results, Watch later or Favorites. Try **Audio** and **Unplayed only** for a commute.

Dwnshelf samples up to 256 matching local titles with known lengths and fits whole titles into your time limit at normal speed. Choose **Reshuffle** for a fresh draw, or uncheck anything you want to skip before choosing **Play mix**.

### Find and organize titles

Press `/` to search. Filter by result type, open details or add a title to the mini-player queue. The five most recent searches you used stay in this tab until you clear them or reload.

In Library, select up to 500 titles across pages and searches. Use `Shift` with a checkbox to select a range on the current page. Choose **Review** to check the list before playing it or editing several titles at once.

### Go from a link to a shelf

[![Subscription inbox with individual items ready for review](./docs/screenshots/inbox-midnight.jpg)](./docs/screenshots/inbox-midnight.jpg)

Choose which new arrivals to save, or turn on automatic downloads for a subscription. Dwnshelf checks the catalog for existing files and keeps the queue across restarts. Stop following a source and the files you saved stay in your library.

In **New videos**, select across pages and review the list before queuing downloads. The review flags titles that are already saved, in progress or unavailable. In **Activity**, select a status count to filter the list.

### Pick up where you left off

<p align="center">
  <a href="./docs/screenshots/mobile-overview-midnight.jpg"><img width="30%" src="./docs/screenshots/mobile-overview-midnight.jpg" alt="Home and Continue watching on a phone"></a>
  &nbsp;
  <a href="./docs/screenshots/mobile-library-daylight.jpg"><img width="30%" src="./docs/screenshots/mobile-library-daylight.jpg" alt="Library in Daylight on a phone"></a>
  &nbsp;
  <a href="./docs/screenshots/mobile-player-midnight.jpg"><img width="30%" src="./docs/screenshots/mobile-player-midnight.jpg" alt="Phone player and playback controls"></a>
</p>

Search subtitles, jump to a chapter or mark a moment for later. With sign-in enabled, each viewer has their own progress, bookmarks, Watch later list and home layout.

In the player, press `Q` to see the queue or `T` to set a sleep timer. Stop at the end of the current title or set a countdown that continues across titles and in the mini-player. Press `?` for all playback shortcuts.

Open **CC → Tracks** to switch audio languages and show up to two text subtitles together. Dwnshelf remembers your choices, timing and appearance for each video.

- Pick an embedded track, use **Add subtitle files** or put matching files beside the video for automatic detection. For `Harbor.mkv`, try `Harbor.en.srt` and `Harbor.zh-Hans.vtt`. SRT, WebVTT, ASS and SSA files work up to 4 MiB each. ASS and SSA display plain dialogue. Bitmap subtitles such as PGS and VobSub are unsupported.
- In **Adjust sync**, change the audio and each subtitle independently in milliseconds. Negative values play earlier, positive values later. **Reset timing** clears the offsets.
- Open **Subtitle appearance** and choose **Primary** or **Second**. Drag the line on the video or move it with the sliders. Choose a color, turn off the background or enable **Pinyin above Chinese** for Mandarin readings with tone marks. The primary transcript also shows pinyin.
- Press `F` or choose **Full screen with subtitles** to keep custom styles visible. Video-only full screen and picture-in-picture rely on the browser's own subtitle support.

[![TV mode with a selected title and a row of large covers](./docs/screenshots/tv-rail-midnight.jpg)](./docs/screenshots/tv-rail-midnight.jpg)

**On a bigger screen** &nbsp; Use `↑` `↓` to change shelves, `←` `→` to browse, `Enter` to play and `Esc` to go back.

## Start your own library

For a fresh local installation, create the folders and copy the settings template once.

```sh
mkdir -p data library imports
cp -n .env.example .env
```

Set `DWNSHELF_LIBRARY_PATH` in `.env` to the folder you want to manage, or start with the empty `./library`. Set `PUID` and `PGID` to a user and group with access to those folders. Then run the server.

```sh
docker compose up -d --build
```

Open **[Dwnshelf](http://127.0.0.1:8080)**. The first scan indexes your files in place. The catalog lives in `./data`, separate from the originals.

> [!IMPORTANT]
> The default installation listens on this computer only and has no login. Configure [access controls](./docs/SETUP.md#sign-in-and-network-access) before sharing it. Everyone admitted can manage the shared library, including deleting files. [Back up the catalog and originals](./docs/SETUP.md#backups-and-upgrades) before making bulk changes.

## Know your way around

| I want to… | Start here |
| --- | --- |
| See the full interface or present it offline | [Gallery and walkthrough](./docs/SCREENSHOTS.md) |
| Connect storage, set up sign-in or tune caches | [Server guide](./docs/SETUP.md) |
| Configure optional sources or import subscriptions | [Source profiles](./docs/SOURCES.md) |
| Change the name, logo, accent or default theme | [Brand guide](./docs/BRAND.md) |
| Understand what is private and what is shared | [Privacy and access](./docs/PRIVACY.md) |
| Run the checks or work on the code | [Development](./docs/SETUP.md#local-development) · [Architecture](./docs/ARCHITECTURE.md) |

<p align="center">
  <img width="36" src="./dwnshelf/static/brand/logo-mark.svg" alt=""><br>
  <sub>Use Dwnshelf only for material you have permission to save.</sub>
</p>
