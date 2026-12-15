"""Operator-supplied source profiles. No remote hosts are enabled by default."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_MAX_PROFILE_BYTES = 64 * 1024


def _hostname(value: str) -> str:
    host = value.casefold().removesuffix(".")
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or any(not _LABEL.fullmatch(label) for label in labels)
        or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
        or labels[-1] in {"localhost", "local", "internal", "lan", "home"}
    ):
        raise ValueError("Expected a DNS hostname without a scheme, port or path")
    return host


Hostname = Annotated[str, AfterValidator(_hostname)]
PathSegment = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,64}$")]


class SourceProfile(BaseModel):
    """Hosts allowed for a single adapter and optional catalog identity."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    host: Hostname
    aliases: tuple[Hostname, ...] = ()
    media_host: Hostname | None = None
    extractor_key: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    creator_path: PathSegment = "creators"
    profile_paths: tuple[PathSegment, ...] = ()
    reserved_paths: tuple[PathSegment, ...] = ()

    @property
    def origin(self) -> str:
        return f"https://{self.host}"

    def allows(self, hostname: str | None) -> bool:
        host = (hostname or "").casefold().removesuffix(".")
        return host == self.host or host in self.aliases

    def allows_media(self, hostname: str | None) -> bool:
        host = (hostname or "").casefold().removesuffix(".")
        return self.allows(host) or bool(
            self.media_host
            and (host == self.media_host or host.endswith(f".{self.media_host}"))
        )

    def matches_url(self, url: str, *, media: bool = False) -> bool:
        if not url or "\\" in url or any(ord(char) <= 32 for char in url):
            return False
        accepts = self.allows_media if media else self.allows
        try:
            parsed = urlsplit(url)
            return (
                parsed.scheme in {"http", "https"}
                and parsed.username is None
                and parsed.password is None
                and parsed.port in {None, 80 if parsed.scheme == "http" else 443}
                and accepts(parsed.hostname)
            )
        except ValueError:
            return False


class SourceProfiles(BaseModel):
    """Each adapter has its own explicit host boundary. ID imports are optional."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    profile: SourceProfile | None = None
    uploads: SourceProfile | None = None
    directory: SourceProfile | None = None
    gallery: SourceProfile | None = None
    group: SourceProfile | None = None
    subscriptions: SourceProfile | None = None

    @model_validator(mode="after")
    def unique_adapters(self) -> SourceProfiles:
        hosts: set[str] = set()
        for profile in (self.profile, self.uploads, self.directory, self.gallery, self.group):
            if profile:
                if hosts.intersection((profile.host, *profile.aliases)):
                    raise ValueError("A host cannot be assigned to more than one adapter")
                hosts.update((profile.host, *profile.aliases))
        return self

    @classmethod
    def load(cls, filename: str) -> SourceProfiles:
        if not filename.strip():
            return cls()
        try:
            with Path(filename.strip()).expanduser().open("rb") as stream:
                raw = stream.read(_MAX_PROFILE_BYTES + 1)
            if len(raw) > _MAX_PROFILE_BYTES:
                raise ValueError("Source profiles must fit in 64 KiB")
            return cls.model_validate_json(raw)
        except OSError:
            raise ValueError("Cannot read DWNSHELF_SOURCE_PROFILES") from None
        except ValidationError as error:
            # Unknown fields, hostnames and input values are private configuration.
            raise ValueError(
                f"Invalid DWNSHELF_SOURCE_PROFILES ({error.error_count()} errors). "
                "Check the JSON syntax, hostnames and adapter settings."
            ) from None
