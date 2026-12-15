from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from .profiles import SourceProfile
from .ytdlp import is_creator_url, validate_public_url

URL_PATTERN = re.compile(r"^https?://", re.IGNORECASE)
REMOTE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,}$")
MAX_IMPORT_CANDIDATES = 10_000
MAX_IMPORT_NODES = 100_000
MAX_IMPORT_DEPTH = 100
MAX_IMPORT_BYTES = 5_000_000


class _ImportLoader(yaml.SafeLoader):
    """Apply resource limits before YAML construction can expand aliases."""

    def __init__(self, stream: str):
        super().__init__(stream)
        self._depth = 0
        self._nodes = 0
        self._flattening: set[int] = set()
        self._expanded_sizes: dict[int, int] = {}
        self._expanded_nodes = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        self._nodes += 1
        if self._nodes > MAX_IMPORT_NODES:
            raise ValueError("Configuration contains too many nodes to import safely")
        if self._depth > MAX_IMPORT_DEPTH:
            raise ValueError("Configuration nesting is too deep to import safely")
        self._depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def flatten_mapping(self, node: Any) -> None:
        identity = id(node)
        if identity in self._expanded_sizes:
            return
        if identity in self._flattening:
            raise ValueError("Recursive YAML aliases are not supported")
        self._flattening.add(identity)
        try:
            # Count logical merge work before PyYAML mutates the mapping. Newer
            # releases collapse duplicate keys, so len(child.value) after
            # flattening would lose the cost of the aliases the child contains.
            expanded_size = 0
            for key, value in node.value:
                if key.tag != "tag:yaml.org,2002:merge":
                    expanded_size += 1
                    continue
                children = value.value if isinstance(value, yaml.SequenceNode) else [value]
                for child in children:
                    if isinstance(child, yaml.MappingNode):
                        self.flatten_mapping(child)
                        child_size = self._expanded_sizes[id(child)]
                        expanded_size += child_size
                        self._expanded_nodes += child_size
                        if max(expanded_size, self._expanded_nodes) > MAX_IMPORT_NODES:
                            raise ValueError("Configuration contains too many nodes to import safely")
            super().flatten_mapping(node)
            self._expanded_sizes[identity] = expanded_size
        finally:
            self._flattening.remove(identity)


@dataclass(frozen=True, slots=True)
class ImportCandidate:
    url: str
    name: str
    kind: str
    config_path: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def infer_kind(url: str, key_hint: str = "") -> str:
    lower_url = url.lower()
    lower_key = key_hint.lower()
    if "playlist" in lower_key or "list=" in lower_url:
        return "playlist"
    if "channel" in lower_key or is_creator_url(url):
        return "channel"
    if "video" in lower_key or "watch?v=" in lower_url or "/watch/" in lower_url:
        return "video"
    return "unknown"


def _display_name(path: list[str], url: str) -> str:
    ignored = {
        "provider", "source", "url", "channel_url", "playlist_url", "video_url", "subscription_value",
        "overrides", "preset", "presets", "__preset__", "music", "channel_id", "playlist_id",
    }
    for part in reversed(path):
        clean = str(part).strip()
        if clean and clean.lower() not in ignored and not clean.startswith("__"):
            return clean
    return url


def parse_ytdl_sub_yaml(
    text: str, *, subscriptions: SourceProfile | None = None
) -> list[ImportCandidate]:
    if len(text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("Configuration is larger than the 5 MB import limit")
    try:
        document = yaml.load(text, Loader=_ImportLoader)
    except RecursionError as exc:
        raise ValueError("Configuration nesting is too deep to import safely") from exc
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc

    candidates: list[ImportCandidate] = []
    seen: set[str] = set()
    visited_containers: set[int] = set()
    active_containers: set[int] = set()
    visited_nodes = 0

    def add(url: str, path: list[str]) -> None:
        clean_url = url.strip().strip('"\'')
        try:
            clean_url = validate_public_url(clean_url)
        except ValueError:
            return
        if clean_url in seen:
            return
        if len(candidates) >= MAX_IMPORT_CANDIDATES:
            raise ValueError(
                f"Configuration contains more than {MAX_IMPORT_CANDIDATES:,} unique URLs"
            )
        seen.add(clean_url)
        hint = path[-1] if path else ""
        candidates.append(
            ImportCandidate(
                url=clean_url,
                name=_display_name(path, clean_url),
                kind=infer_kind(clean_url, hint),
                config_path=".".join(path),
            )
        )

    def walk(value: Any, path: list[str], depth: int = 0) -> None:
        nonlocal visited_nodes
        visited_nodes += 1
        if visited_nodes > MAX_IMPORT_NODES:
            raise ValueError("Configuration contains too many nodes to import safely")
        if depth > MAX_IMPORT_DEPTH:
            raise ValueError("Configuration nesting is too deep to import safely")
        if isinstance(value, dict):
            identity = id(value)
            if identity in active_containers:
                raise ValueError("Recursive YAML aliases are not supported")
            if identity in visited_containers:
                return
            visited_containers.add(identity)
            active_containers.add(identity)
            try:
                for key, child in value.items():
                    key_text = str(key)
                    if URL_PATTERN.match(key_text):
                        add(key_text, path + ["<key>"])
                    walk(child, path + [key_text], depth + 1)
            finally:
                active_containers.remove(identity)
        elif isinstance(value, list):
            identity = id(value)
            if identity in active_containers:
                raise ValueError("Recursive YAML aliases are not supported")
            if identity in visited_containers:
                return
            visited_containers.add(identity)
            active_containers.add(identity)
            try:
                for index, child in enumerate(value):
                    walk(child, path + [str(index)], depth + 1)
            finally:
                active_containers.remove(identity)
        elif isinstance(value, str):
            if URL_PATTERN.match(value.strip()):
                add(value, path)
            elif path and REMOTE_ID_PATTERN.fullmatch(value.strip()):
                field = path[-1].casefold()
                if field not in {"channel_id", "playlist_id"}:
                    return
                if not subscriptions:
                    raise ValueError(
                        "ID-only subscriptions require a subscriptions host in "
                        "DWNSHELF_SOURCE_PROFILES. You can also provide complete URLs."
                    )
                prefix = "channel/" if field == "channel_id" else "playlist?list="
                add(f"{subscriptions.origin}/{prefix}{value.strip()}", path)

    walk(document, [])
    return candidates


def read_import_file(path_value: str, allowed_root: Path | None) -> str:
    if allowed_root is None:
        raise ValueError("Server-path imports are disabled; paste the YAML or configure an import root")
    root = allowed_root.resolve()
    path = Path(path_value).expanduser().resolve()
    if path != root and root not in path.parents:
        raise ValueError("Import path is outside the configured ytdl-sub config root")
    if not path.is_file():
        raise ValueError("Import path is not a readable file")
    with path.open("rb") as handle:
        contents = handle.read(MAX_IMPORT_BYTES + 1)
    if len(contents) > MAX_IMPORT_BYTES:
        raise ValueError("Configuration is larger than the 5 MB import limit")
    try:
        return contents.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Configuration must be UTF-8 text") from exc
