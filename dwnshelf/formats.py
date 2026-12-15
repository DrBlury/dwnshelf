"""Recognised file suffixes. Format filters describe the file, not its streams."""

from typing import Literal, get_args

AudioFormat = Literal["aac", "flac", "m4a", "mp3", "ogg", "opus", "wav"]
VideoFormat = Literal["3gp", "avi", "m4v", "mkv", "mov", "mp4", "ts", "webm", "wmv"]
FileFilter = Literal["", "audio", "video", AudioFormat, VideoFormat]
FORMAT_GROUPS = {"audio": get_args(AudioFormat), "video": get_args(VideoFormat)}
MEDIA_EXTENSIONS = {f".{key}" for group in FORMAT_GROUPS.values() for key in group}


def format_expression() -> str:
    """SQLite expression for the indexed suffix. Never expose a path fragment."""
    clauses = []
    for length in sorted({len(suffix) for suffix in MEDIA_EXTENSIONS}):
        choices = ", ".join(
            f"'{suffix}'"
            for suffix in sorted(MEDIA_EXTENSIONS)
            if len(suffix) == length
        )
        clauses.append(
            f"WHEN lower(substr(file_path, -{length})) IN ({choices}) "
            f"THEN lower(substr(file_path, -{length - 1}))"
        )
    return "CASE " + " ".join(clauses) + " END"


# Use local media demuxers only, never playlists or network resources.
INPUT_OPTIONS = (
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mpegts,asf,avi,aac,ogg,wav,flac,mp3",
    "-max_streams",
    "32",
)
