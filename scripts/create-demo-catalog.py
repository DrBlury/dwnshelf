#!/usr/bin/env python3
"""Build a fictional, playable catalog or serve a disposable one on loopback."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from dwnshelf.catalog import Catalog
from dwnshelf.db import Database

# Each short is a sound postcard with original tones, a waveform and local captions.
# Keep the first eight entries stable for browser regression tests.
POSTCARDS = (
    (
        "Field Notes",
        "Quiet Morning at Lake Vela",
        "vela.webp",
        42,
        "20261208",
        "A canoe, a red roof and the first sliver of sunlight on an alpine lake.",
        "Travel,Mountains,Dawn",
        ("Before sunrise", "Paddle strokes", "Light on the water"),
    ),
    (
        "Northbound",
        "Coastal Rail in Spring",
        "rail.webp",
        34,
        "20261204",
        "The last two cars of the local train take the long way around the bay.",
        "Travel,Rail,Coast",
        ("First departure", "Cherry trees", "Around the bay"),
    ),
    (
        "Northbound",
        "A Walk Through Old Harbor",
        "harbor.webp",
        27,
        "20261129",
        "Down a cobbled street at blue hour, a single red umbrella heads for the docks.",
        "Travel,Coast,City",
        ("After the rain", "The old town", "Boats at dusk"),
    ),
    (
        "Signal Workshop",
        "Midnight in the Studio",
        "studio.webp",
        48,
        "20261128",
        "A reel of tape and a row of amber lights set the tempo for a late session.",
        "Music,Studio,Craft",
        ("Tuning up", "A second voice", "Last take"),
    ),
    (
        "Common Ground",
        "Four Herbs for Small Spaces",
        "garden.webp",
        24,
        "20261125",
        "An entire kitchen garden is tucked into the warmest corner of a small balcony.",
        "Home,Gardening",
        ("Morning dew", "Basil leaves", "The balcony"),
    ),
    (
        "Field Notes",
        "Summer on the Dunes",
        "dunes.webp",
        36,
        "20261118",
        "Three walkers trace a mile of winding sand before the last light fades.",
        "Travel,Desert,Sunset",
        ("Long shadows", "The crossing", "Wind over sand"),
    ),
    (
        "Common Ground",
        "The Shape of Clay",
        "pottery.webp",
        30,
        "20261113",
        "A new vessel slowly takes shape between two steady hands.",
        "Studio,Home,Craft",
        ("Centering", "Drawing up the walls", "The final rim"),
    ),
    (
        "Signal Workshop",
        "Below the Surface",
        "ocean.webp",
        45,
        "20261108",
        "A low, resonant chord follows a humpback whale into the deep blue.",
        "Music,Ocean,Coast",
        ("Sunlight", "Beneath the waves", "Open water"),
    ),
    (
        "Paper Trails",
        "Between Two Peaks",
        "alpine-lake.png",
        20,
        "20261022",
        "A paper mountain range in six shades of blue.",
        "Illustration,Mountains",
        ("Folding the peaks", "Snow caps", "The shoreline"),
    ),
    (
        "Paper Trails",
        "The Little Local",
        "coastal-train.png",
        26,
        "20261021",
        "A postcard for the smallest train on the coast.",
        "Illustration,Rail",
        ("Windows", "Coastal hills", "The little local"),
    ),
    (
        "Paper Trails",
        "City Blocks",
        "city-walk.png",
        28,
        "20261017",
        "Geometric cutouts form a skyline in the last rays of daylight.",
        "Illustration,City",
        ("Building blocks", "First lights", "The avenue"),
    ),
    (
        "Paper Trails",
        "Indigo Tape",
        "studio-session.png",
        21,
        "20261012",
        "A study in circles, ribbons and the sound of blue.",
        "Illustration,Studio,Music",
        ("The spindle", "Moving tape", "Blue hour"),
    ),
    (
        "Paper Trails",
        "A Garden in Paper",
        "garden-workshop.png",
        25,
        "20261009",
        "Simple paper leaves reach for an illustrated sun.",
        "Illustration,Gardening,Home",
        ("The roof", "Paper leaves", "Sunshine"),
    ),
    (
        "Signal Workshop",
        "Wake Lines",
        "ocean.webp",
        36,
        "20261107",
        "A bright counterpoint ripples over a quiet bass line.",
        "Music,Ocean",
        ("Departure", "Mist", "Turning south"),
    ),
    (
        "Signal Workshop",
        "Sea Glass",
        "ocean.webp",
        48,
        "20261106",
        "A slow melody settles into the space between the waves.",
        "Music,Ocean",
        ("Low tide", "Stillness", "Return"),
    ),
)


def soundtrack(index: int, duration: int) -> str:
    """A quiet, deterministic plucked melody. Each postcard has a different key and pulse."""
    root = 110 * 2 ** ((index * 5 % 12) / 12)
    beat = duration / 8
    melody = [12, 19, 16, 24, 21, 19, 14, 16]
    melody = melody[index % 8 :] + melody[: index % 8]
    notes = "+".join(
        f"eq(ld(0),{i})*{root * 2 ** (step / 12):.5f}" for i, step in enumerate(melody)
    )
    # Round the drones to whole cycles so the phrase loops without a click.
    base = round(root * duration) / duration
    fifth = round(root * 1.501 * duration) / duration
    tones = (
        f"st(0,mod(floor(t/{beat}),8));st(1,mod(t,{beat}));st(2,2*PI*({notes})*ld(1));"
        f"0.035*sin(2*PI*{base}*t)+0.02*sin(2*PI*{fifth}*t)"
        f"+0.31*sin(PI*ld(1)/{beat})*exp(-3*ld(1))*(sin(ld(2))+0.12*sin(2*ld(2)))"
    )
    return f"aevalsrc='{tones}':s=24000:d={duration}"


def ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-cpucount", "2", *args],
        check=True,
        timeout=120,
    )


def encode(path: Path, art: Path, index: int, duration: int, fixture: bool) -> None:
    if path.suffix == ".flac":
        score = f"sine=f=430:d={duration}" if fixture else soundtrack(index, 9)
        ffmpeg(
            "-f",
            "lavfi",
            "-i",
            score,
            "-af",
            f"aloop=loop=-1:size={9 * 24000},afade=t=in:d=0.4,afade=t=out:st={duration - 2}:d=2",
            "-t",
            str(duration),
            "-c:a",
            "flac",
            str(path),
        )
        return
    h264 = [
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
    ]
    if fixture:
        video = [
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x203050:s=160x90:r=10:d={duration}",
        ]
        if index != 2:
            ffmpeg(*video, *h264, str(path))
            return
        # A real multi-language file for the player tests, alongside its VTT.
        with tempfile.TemporaryDirectory() as directory:
            inputs = []
            for name, cue in (("de", "Am Meer"), ("fr", "Au bord de la mer")):
                subtitle = Path(directory) / f"{name}.srt"
                subtitle.write_text(f"1\n00:00:01,000 --> 00:00:09,000\n{cue}\n")
                inputs.extend(["-i", str(subtitle)])
            ffmpeg(
                *video,
                "-f", "lavfi", "-i", f"sine=f=430:d={duration}",
                "-f", "lavfi", "-i", f"sine=f=860:d={duration}",
                *inputs, "-map", "0:v", "-map", "1:a", "-map", "2:a",
                "-map", "3:s", "-map", "4:s", *h264, "-c:a", "aac", "-c:s", "mov_text",
                "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=deu",
                "-metadata:s:s:0", "language=deu", "-metadata:s:s:1", "language=fra",
                str(path),
            )
        return
    # Encode one musical phrase. Repeat compressed frames and add the audio
    # envelope once, keeping the runtime short even on small NAS CPUs.
    phrase = 5 + index % 4
    graph = (
        "[0:v]scale=1280:720,setsar=1,format=yuv420p,loop=-1:1:0,setpts=N/24/TB[cover];"
        "[1:a]asplit[score][wave];"
        "[wave]showwaves=s=1000x98:mode=p2p:colors=white@0.78:rate=24:scale=sqrt:"
        "draw=full,format=rgba[trace];"
        "[cover][trace]overlay=x=(W-w)/2:y=H-h-72:shortest=1[out]"
    )
    with tempfile.TemporaryDirectory() as temp:
        loop = str(Path(temp) / "phrase.nut")
        ffmpeg(
            "-framerate",
            "24",
            "-i",
            str(art),
            "-f",
            "lavfi",
            "-i",
            soundtrack(index, phrase),
            "-lavfi",
            graph,
            "-map",
            "[out]",
            "-map",
            "[score]",
            "-t",
            str(phrase),
            *h264,
            "-bf",
            "0",
            "-c:a",
            "pcm_s16le",
            loop,
        )
        ffmpeg(
            "-stream_loop",
            "-1",
            "-i",
            loop,
            "-t",
            str(duration),
            "-c:v",
            "copy",
            "-af",
            f"aecho=0.8:0.9:220|450:0.35|0.2,afade=in:d=1,afade=out:st={duration - 3}:d=3",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(path),
        )


def build(data_dir: Path, library_dir: Path, assets_dir: Path, fixture: bool) -> None:
    database_path = data_dir / "dwnshelf.sqlite3"
    if database_path.exists():
        raise ValueError(f"refusing to replace existing demo database: {database_path}")
    if library_dir.exists() and any(library_dir.iterdir()):
        raise ValueError(f"refusing to use non-empty demo library: {library_dir}")
    if data_dir.resolve().is_relative_to(library_dir.resolve()):
        raise ValueError("the demo catalog must be outside the media folder")
    data_dir.mkdir(parents=True, exist_ok=True)
    library_dir.mkdir(parents=True, exist_ok=True)
    db = Database(database_path)
    db.initialize()
    catalog = Catalog(db)
    creators: dict[str, int] = {}
    sources: dict[str, int] = {}
    videos: list[int] = []
    # The album order is deliberately different from the order on disk.
    albums = {
        "Waterlines": [8, 15, 14],
        "Changing Light": [1, 6],
        "Handmade": [7, 5],
        "Along the Coast": [3, 2],
        "Cut from Paper": [9, 10, 11, 12, 13],
    }
    # Each tuple is one season, in viewing order.
    shows = {
        "The Scenic Route": ((3, 2), (1, 6)),
        "Studio Visits": ((4, 7, 5),),
        "Postcards on Paper": ((9, 10, 11), (12, 13)),
    }
    items = POSTCARDS[:8] if fixture else POSTCARDS
    for i, (creator, title, art, seconds, date, synopsis, tags, names) in enumerate(
        items, 1
    ):
        if creator not in creators:
            slug = creator.lower().replace(" ", "-")
            creators[creator] = db.upsert_creator(
                name=creator,
                extractor="demo",
                external_id=f"demo-{slug}",
                directory_name=creator,
            )
            sources[creator] = db.upsert_source(
                url=f"https://example.com/{slug}",
                kind="channel",
                title=creator,
                creator_id=creators[creator],
                auto_download=creator != "Paper Trails",
                metadata={"demo": True},
            )
            db.mark_source_checked(sources[creator], "active")
        duration = 12 if fixture else seconds
        folder = library_dir / creator
        folder.mkdir(exist_ok=True)
        media = folder / (title + (".flac" if art == "ocean.webp" else ".mp4"))
        cover = folder / f"{title}{Path(art).suffix}"
        shutil.copyfile(assets_dir / art, cover)
        print(f"Creating sound postcard {i}/{len(items)} · {title}", flush=True)
        encode(media, cover, i, duration, fixture)
        chapters = [
            {"title": name, "start_time": n * duration // 3}
            for n, name in enumerate(names)
        ]
        captions = ["WEBVTT\n"]
        for n, name in enumerate(names):
            start, end = n * duration // 3, (n + 1) * duration // 3
            captions.append(f"00:00:{start:02d}.000 --> 00:00:{end:02d}.000\n{name}\n")
        (folder / f"{title}.en.vtt").write_text("\n".join(captions), encoding="utf-8")
        metadata = {
            "id": f"demo-video-{i}",
            "extractor": "demo",
            "title": title,
            "channel": creator,
            "channel_id": f"demo-{creator.lower().replace(' ', '-')}",
            "webpage_url": f"https://example.com/watch/demo-video-{i}",
            "tags": tags.split(","),
            "duration": duration,
            "upload_date": date,
            "chapters": chapters,
        }
        for series, seasons in shows.items():
            for season, ids in enumerate(seasons, 1):
                if i in ids:
                    metadata.update(series=series, season_number=season, episode_number=ids.index(i) + 1)
        for album, tracks in albums.items():
            if i in tracks:
                metadata.update(album=album, album_artist=creator, track_number=tracks.index(i) + 1)
        sidecar = folder / f"{title}.info.json"
        sidecar.write_text(json.dumps(metadata), encoding="utf-8")
        video_id, _ = db.upsert_video(
            extractor="demo",
            media_id=metadata["id"],
            source_url=metadata["webpage_url"],
            title=title,
            creator_id=creators[creator],
            creator_name=creator,
            upload_date=date,
            duration_seconds=duration,
            thumbnail_path=str(cover),
            file_path=str(media),
            metadata_path=str(sidecar),
            file_size_bytes=media.stat().st_size,
            status="available",
            raw_metadata=metadata,
        )
        catalog.edit_notes([video_id], tags=[], action="replace", synopsis=synopsis)
        db.link_source_video(sources[creator], video_id, i)
        videos.append(video_id)
        if i in (1, 4) or (not fixture and i in (8, 10, 12)):
            db.set_video_favorite(video_id, True)
        if i in (2, 4, 5) or (not fixture and i == 6):
            position = {2: 0.33, 4: 0.68, 5: 0.46, 6: 0.18}[i]
            db.save_playback(
                "local", video_id, position=int(duration * position), duration=duration
            )
        if i in (3, 9):
            db.save_playback("local", video_id, watched=True)
        # Keep the lead artwork and shelves stable regardless of encoder speed.
        stamp = f"{date[:4]}-{date[4:6]}-{date[6:]}T12:00:00+00:00"
        with db.connect() as conn:
            conn.execute(
                "UPDATE videos SET downloaded_at=? WHERE id=?", (stamp, video_id)
            )

    # A companion series gives the manual inbox something to review without
    # contacting a provider or sharing a single file with an operator's library.
    maker = "Field Notes" if fixture else "Paper Trails"
    for n, (title, art) in enumerate(
        [
            ("Drawing a Mountain Range", "alpine-lake.png"),
            ("Building a Skyline", "city-walk.png"),
            ("Cutting the First Leaves", "garden-workshop.png"),
            ("Drawing with Circles", "studio-session.png"),
        ],
        1,
    ):
        cover = library_dir / maker / f"Study {n}.png"
        shutil.copyfile(assets_dir / art, cover)
        pending, _ = db.upsert_video(
            extractor="demo",
            media_id=f"demo-study-{n}",
            source_url=f"https://example.com/watch/demo-study-{n}",
            title=title,
            creator_id=creators[maker],
            creator_name=maker,
            upload_date=f"202612{15 - n:02d}",
            duration_seconds=216 + n * 171,
            thumbnail_path=str(cover),
        )
        db.link_source_video(sources[maker], pending, len(videos) + n)
    db.save_collection(
        name="Weekend projects",
        video_ids=[videos[3], videos[4], videos[6]],
        description="A record, a windowsill garden and a first turn at the wheel.",
    )
    db.save_collection(
        name="Out of town",
        video_ids=videos[:3],
        description="A slow trip from the lakeshore to the coast.",
    )
    if not fixture:
        db.save_collection(name="Paper postcards", video_ids=videos[8:13])
        db.save_collection(
            name="Blue hour",
            video_ids=[videos[7], videos[0], videos[2]],
            description="A whale, an alpine lake and a harbor after the rain.",
        )
        catalog.watch_later("local", [videos[i] for i in [7, 6, 2, 8, 9]], True)
        catalog.save_bookmark("local", videos[0], 14000, "Paddle strokes")
        catalog.save_bookmark("local", videos[2], 18000, "The lights come on")
        catalog.save_view(
            "local",
            "Short evenings",
            {"duration": "max:30", "watch": "unplayed"},
            True,
            None,
        )
        catalog.save_view("local", "On the coast", {"tag": "Coast"}, False, None)
    for index in (1, 2, 6, 3):
        transfer = db.create_job("download_video", video_id=videos[index - 1])
        db.update_job(
            transfer, status="completed", progress=1.0, message="Download completed"
        )
    for kind, message in [
        ("scan_library", "Library is up to date"),
        ("sync_source", "No new videos found"),
    ]:
        job = db.create_job(kind, message=message)
        db.update_job(job, status="completed", progress=1, message=message)
    print(f"Demo catalog ready at {database_path}", flush=True)


def login_page() -> str:
    """Render the real sign-in screen without opening a connection to an issuer."""
    import secrets

    from fastapi.testclient import TestClient

    from dwnshelf.config import Config
    from dwnshelf.main import create_app

    with tempfile.TemporaryDirectory(prefix="dwnshelf-login-") as root:
        config = Config(
            data_dir=Path(root) / "data",
            library_dir=Path(root) / "library",
            database_path=Path(root) / "data" / "demo.sqlite3",
            worker_enabled=False,
            scan_on_start=False,
            site_theme="daylight",
            oidc_issuer_url="https://identity.example.com",
            oidc_client_id="fictional",
            oidc_client_secret=secrets.token_urlsafe(),
            oidc_redirect_uri="https://media.example.com/auth/callback",
            oidc_provider_name="ZITADEL",
            oidc_allowed_emails=frozenset({"viewer@example.com"}),
            auth_session_secret=secrets.token_urlsafe(48),
        )
        with TestClient(create_app(config), follow_redirects=False) as client:
            response = client.get("/login")
            response.raise_for_status()
            return response.text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--login-page",
        action="store_true",
        help="Render a fictional sign-in page to stdout for screenshots",
    )
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--library-dir", type=Path)
    parser.add_argument(
        "--assets-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs" / "demo-assets",
    )
    parser.add_argument(
        "--test-fixture",
        action="store_true",
        help="Use short low-resolution browser fixtures",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve an isolated temporary catalog until Ctrl-C",
    )
    parser.add_argument("--port", type=int, default=18635)
    args = parser.parse_args()
    if args.login_page:
        print(login_page())
        return
    if not shutil.which("ffmpeg"):
        parser.error("FFmpeg with libx264 is required")
    if args.serve:
        if args.data_dir or args.library_dir:
            parser.error("--serve always uses disposable directories")
        import uvicorn

        from dwnshelf.config import Config
        from dwnshelf.main import create_app

        with tempfile.TemporaryDirectory(prefix="dwnshelf-demo-") as root:
            data, library = Path(root) / "data", Path(root) / "library"
            build(data, library, args.assets_dir, args.test_fixture)
            config = Config(
                data_dir=data,
                library_dir=library,
                database_path=data / "dwnshelf.sqlite3",
                worker_enabled=False,
                scan_on_start=False,
                site_theme="midnight",
                trusted_hosts=("127.0.0.1", "localhost"),
            )
            uvicorn.run(
                create_app(config), host="127.0.0.1", port=args.port, access_log=False
            )
    elif args.data_dir and args.library_dir:
        try:
            build(args.data_dir, args.library_dir, args.assets_dir, args.test_fixture)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        parser.error("use --serve or specify both --data-dir and --library-dir")


if __name__ == "__main__":
    main()
