from __future__ import annotations

import shutil
import subprocess
from array import array
from itertools import pairwise
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dwnshelf.main import create_app


def add(app, path: Path) -> str:
    video_id = app.state.database.upsert_video(
        extractor="local",
        title="Example",
        creator_id=None,
        creator_name=None,
        source_url=None,
        media_id=path.name,
        status="available",
        file_path=str(path),
    )[0]
    return f"/api/videos/{video_id}"


def ffmpeg(*args, data=None):
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", *args],
        input=data,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires FFmpeg"
)
def test_embedded_tracks_are_selected_by_type_and_audio_seeks(config):
    app = create_app(config)
    root = config.library_dir
    video = root / "summer.mkv"
    first = root / "one.srt"
    second = root / "two.srt"
    first.write_text("1\n00:00:00,500 --> 00:00:02,000\nHello\n")
    second.write_text("1\n00:00:00,750 --> 00:00:02,500\nBonjour\n")
    (root / "summer.en.forced.srt").write_bytes(first.read_bytes())
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=s=128x72:d=3",
        "-f",
        "lavfi",
        "-i",
        "sine=f=430:d=3",
        "-f",
        "lavfi",
        "-i",
        "sine=f=860:d=3",
        "-i",
        str(first),
        "-i",
        str(second),
        "-map",
        "0",
        "-map",
        "1",
        "-map",
        "3",
        "-map",
        "2",
        "-map",
        "4",
        "-metadata:s:a:0",
        "language=eng",
        "-metadata:s:a:1",
        "language=fra",
        "-metadata:s:s:0",
        "language=eng",
        "-metadata:s:s:1",
        "language=fra",
        "-metadata:s:a:0",
        "title=private title",
        "-disposition:s:1",
        "forced",
        "-c:v",
        "ffv1",
        "-c:a",
        "flac",
        "-c:s:0",
        "srt",
        "-c:s:1",
        "ass",
        str(video),
    )
    original = video.read_bytes()
    base = add(app, video)
    with TestClient(app) as client:
        response = client.get(base + "/tracks?include_audio=true")
        assert "private title" not in response.text and "summer" not in response.text
        tracks = response.json()
        assert tracks["inspected"]
        subtitles = tracks["subtitles"]
        assert [t["language"] for t in subtitles] == ["en", "eng", "fra"]
        assert subtitles[0]["kind"] == subtitles[2]["kind"] == "forced"
        assert client.get(base + "/tracks").json() == subtitles
        for track, word in zip(subtitles, ["Hello", "Hello", "Bonjour"], strict=True):
            result = client.get(base + "/tracks/" + track["key"])
            assert result.headers["content-type"].startswith("text/vtt")
            assert "no-store" in result.headers["cache-control"]
            assert result.text.startswith("WEBVTT") and word in result.text
        assert [t["language"] for t in tracks["audio"]] == ["eng", "fra"]
        for track, frequency in zip(tracks["audio"], [430, 860], strict=True):
            index = track["index"]
            audio = client.get(f"{base}/audio/{index}?start=1")
            assert audio.headers["content-type"] == "audio/mpeg"
            assert "no-store" in audio.headers["cache-control"]
            pcm = array(
                "h",
                ffmpeg(
                    "-i",
                    "pipe:0",
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "-f",
                    "s16le",
                    "pipe:1",
                    data=audio.content,
                ),
            )
            assert len(pcm) / 8000 == pytest.approx(2, abs=0.1)
            # Count rising zero crossings over one second of each decoded tone.
            tone = pcm[4000:12001]
            crossings = sum(a <= 0 < b for a, b in pairwise(tone))
            assert crossings == pytest.approx(frequency, abs=2)
            assert client.get(f"{base}/tracks/embedded-{index}").status_code == 404
        assert client.get(base + "/audio/2").status_code == 404
        assert client.get(base + "/audio/0").status_code == 404
        assert client.get(base + "/audio/1?start=-1").status_code == 422
        assert client.get(base + "/tracks/embedded-0").status_code == 404
        assert not app.state.service.copies.root.exists()
        assert video.read_bytes() == original

        # The cached inspection must not survive replacement of the original.
        video.write_bytes(b"invalid")
        result = client.get(base + "/tracks?include_audio=true").json()
        assert not result["inspected"] and result["subtitles"] == subtitles[:1]
        assert result["audio"] == [] and result["preferences"] is None
        assert result["scope"] != tracks["scope"]
        assert not client.get(base + "/audio/1").is_success
        assert not client.get(base + "/tracks/embedded-2").is_success


def test_track_routes_confine_original_and_handle_bitmap_subtitles(
    config, tmp_path, monkeypatch
):
    app = create_app(config)
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"private")
    video = config.library_dir / "item.mkv"
    video.symlink_to(outside)
    base = add(app, video)
    with TestClient(app) as client:
        for path in ("/tracks", "/tracks/embedded-2", "/audio/1"):
            assert client.get(base + path).status_code == 404
        video.unlink()
        video.write_bytes(b"video")

        async def bitmap(*args, **kwargs):
            return b'{"streams":[{"codec_type":"subtitle","index":2,"codec_name":"hdmv_pgs_subtitle"}]}'

        monkeypatch.setattr("dwnshelf.compatibility.read_output", bitmap)
        [subtitle] = client.get(base + "/tracks").json()
        assert subtitle["supported"] is False
        assert client.get(base + "/tracks/" + subtitle["key"]).status_code == 404


@pytest.mark.parametrize("suffix", ["ass", "ssa"])
def test_sidecar_uses_exact_stem_and_retains_dialogue_only(config, suffix):
    app = create_app(config)
    root = config.library_dir
    video = root / "Sea.mp4"
    video.write_bytes(b"media")
    dialog = (
        "[Events]\nComment: ignored\n"
        r"Dialogue: 0,0:00:01.20,0:00:03.45,Default,,0,0,0,,{\i1}One, two\N<Three>"
        "\n"
        r"Dialogue: 0,0:00:04.20,0:00:06.45,Default,,0,0,0,,{\p1}m 2 3"
    )
    (root / f"SEA.pt_BR.sdh.{suffix}").write_text(dialog)
    (root / f"Sea2.en.{suffix}").write_text(dialog)
    base = add(app, video)
    with TestClient(app) as client:
        [track] = client.get(base + "/tracks").json()
        assert track["language"] == "pt-BR" and track["kind"] == "sdh"
        assert client.get(base + "/tracks/" + track["key"]).text == (
            "WEBVTT\n\n00:00:01.200 --> 00:00:03.450\nOne, two\n&lt;Three&gt;\n"
        )
