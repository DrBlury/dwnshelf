"""Read-only, same-stem subtitle tracks for the browser's native video controls."""

from __future__ import annotations

import hashlib
import html
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

MAX_CAPTION_BYTES = 4 * 1024 * 1024
# movie.vtt, movie.en.srt, movie.pt-BR.forced.ass, movie.en-orig.vtt
TRACK_SUFFIX = re.compile(
    r"(?:\.((?!(?:sdh|cc)\.)[a-z]{2,3}(?:[-_][a-z0-9]{2,8}){0,3}))?"
    r"(?:\.(forced|sdh|cc|orig))?\.(vtt|srt|ass|ssa)",
    re.IGNORECASE | re.ASCII,
)
TIMING = re.compile(
    r"(\d{1,3}:[0-5]\d:[0-5]\d)[,.](\d{3})\s*-->\s*"
    r"(\d{1,3}:[0-5]\d:[0-5]\d)[,.](\d{3})(?:\s+.*)?"
)
ASS_TIME = re.compile(r"(\d{1,3}:[0-5]\d:[0-5]\d)\.(\d{2})")


@dataclass(frozen=True)
class Track:
    path: Path
    key: str
    language: str
    kind: str

    def public(self) -> dict[str, str]:
        return {
            "key": self.key,
            "language": self.language,
            "kind": self.kind,
            "format": self.path.suffix[1:].upper(),
        }


def find_tracks(file_path: str | None, library_root: Path) -> list[Track]:
    if not file_path:
        return []
    tracks = []
    try:
        media = Path(file_path).resolve(strict=True)
        if not media.is_relative_to(library_root.resolve()) or not media.is_file():
            return []
        for path in media.parent.iterdir():
            if path.name[: len(media.stem)].casefold() != media.stem.casefold():
                continue
            match = TRACK_SUFFIX.fullmatch(path.name[len(media.stem) :])
            if not match:
                continue
            try:
                info = path.lstat()
            except OSError:
                continue
            if (
                not stat.S_ISREG(info.st_mode)
                or not 0 < info.st_size <= MAX_CAPTION_BYTES
            ):
                continue
            key = hashlib.sha256(os.fsencode(path.name)).hexdigest()[:20]
            language = (match[1] or "und").replace("_", "-")
            tracks.append(Track(path, key, language, match[2] or ""))
            if len(tracks) == 32:
                break
    except (OSError, RuntimeError):
        return []
    return sorted(tracks, key=lambda track: track.path.name)


def _ass_to_vtt(contents: str) -> str:
    # Standard SSA and ASS both put Start/End in columns 2/3 and Text last.
    # Keep dialogue and line breaks. Fonts, drawings and overrides stay inert.
    cues = []
    for line in contents.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        columns = line.split(",", 9)
        if len(columns) != 10 or re.search(r"\{[^{}]*\\p[1-9]", columns[9]):
            continue
        times = []
        for field in columns[1:3]:
            if match := ASS_TIME.fullmatch(field.strip()):
                times.append(f"{match[1].zfill(8)}.{match[2]}0")
        text = re.sub(r"\{[^{}]*\}", "", columns[9]).strip()
        text = re.sub(r"\\[Nn]", "\n", text.replace(r"\h", " ")).strip()
        if len(times) == 2 and text:
            cues.append(f"{times[0]} --> {times[1]}\n{html.escape(text, quote=False)}")
    if not cues:
        raise ValueError("No readable subtitles")
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def _srt_to_vtt(contents: str) -> str:
    cues = []
    for block in re.split(r"\n[ \t]*\n", contents.strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        if len(lines) < 2 or not (timing := TIMING.fullmatch(lines[0].strip())):
            continue
        start, ms, end, ms_end = timing.groups()
        text = "\n".join(lines[1:])
        text = html.escape(
            re.sub(r"</?(?:i|b|u)>", "", text, flags=re.IGNORECASE), quote=False
        )
        cues.append(f"{start.zfill(8)}.{ms} --> {end.zfill(8)}.{ms_end}\n{text}")
    if not cues:
        raise ValueError("No readable subtitles")
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def read_track(track: Track) -> str:
    # Do not follow a replacement symlink or block on a substituted FIFO.
    with open(
        track.path,
        "rb",
        opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK),
    ) as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Invalid subtitle file")
        data = handle.read(MAX_CAPTION_BYTES + 1)
    if len(data) > MAX_CAPTION_BYTES:
        raise ValueError("Subtitle file is too large")
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    if track.path.suffix.lower() == ".srt":
        return _srt_to_vtt(text)
    if track.path.suffix.lower() in {".ass", ".ssa"}:
        return _ass_to_vtt(text)
    if not re.match(r"^WEBVTT(?:[ \t\n]|$)", text):
        raise ValueError("Not a WebVTT subtitle file")
    return text
