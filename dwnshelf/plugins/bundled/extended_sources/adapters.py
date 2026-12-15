from __future__ import annotations

import base64
import binascii
import html
import http.cookiejar
import json
import math
import re
import time
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import (
    parse_qs,
    quote,
    unquote,
    urlencode,
    urljoin,
    urlparse,
    urlunparse,
)

from curl_cffi import requests

from ....profiles import SourceProfile
from ...base import AdaptedSource, SourceAdapterError
from ...network import load_cookie_file, run_adapter_probe, safe_request


class GroupLoginRequiredError(SourceAdapterError):
    """Raised when the adapter rejected the current authenticated session."""


class _ConfiguredAdapter:
    """Bind the host policy and catalog identity to one configured adapter."""

    extractor = "generic"
    extractor_key = "Generic"

    def _bind(self, profile: SourceProfile) -> None:
        self.profile = profile
        if profile.extractor_key:
            self.extractor_key = profile.extractor_key
            self.extractor = profile.extractor_key.casefold()

    def _is_allowed_host(self, hostname: str | None) -> bool:
        return self.profile.allows(hostname)


class ProfileSourceAdapter(_ConfiguredAdapter):
    """Expand a paginated JSON creator profile into individual entries."""

    extractor = "profile"
    extractor_key = "Profile"
    _PAGE_SIZE = 36
    _MAX_RESPONSE_BYTES = 5_000_000
    _PROFILE_PREFIXES: ClassVar[set[str]] = {"channels", "creators", "profiles"}
    _RESERVED_BARE_PATHS: ClassVar[set[str]] = {
        "account",
        "best",
        "c",
        "channels-index",
        "embedframe",
        "favorite",
        "lang",
        "mobile",
        "profileslist",
        "rss",
        "search-video",
        "tags",
        "video-playlists",
        "videos-i-like",
    }

    def __init__(
        self,
        *,
        profile: SourceProfile,
        cookie_file: Path | None = None,
        session_factory: Callable[[], Any] = requests.Session,
        sleeper: Callable[[float], None] = time.sleep,
        timeout_seconds: float = 30,
    ):
        self._bind(profile)
        self.cookie_file = cookie_file
        self._session_factory = session_factory
        self._sleeper = sleeper
        self.timeout_seconds = timeout_seconds

    def _profile_path(self, url: str) -> str | None:
        if not self.profile.matches_url(url):
            return None
        parsed = urlparse(url)
        if "/" in parsed.fragment:
            return None
        segments = [unquote(piece) for piece in parsed.path.split("/") if piece]
        if not segments:
            return None
        first = segments[0].casefold()
        if (
            first in self._PROFILE_PREFIXES or first in self.profile.profile_paths
        ) and len(segments) >= 2:
            if segments[1] in {".", ".."}:
                return None
            return f"{first}/{quote(segments[1], safe='-._~')}"
        if len(segments) != 1:
            return None
        if (
            first in self._RESERVED_BARE_PATHS
            or first in self.profile.reserved_paths
            or first.startswith("video")
        ):
            return None
        if segments[0] in {".", ".."}:
            return None
        return quote(segments[0], safe="-._~")

    def supports(self, url: str) -> bool:
        return self._profile_path(url) is not None

    @staticmethod
    def _without_fragment(url: str) -> str:
        parsed = urlparse(url)
        return urlunparse(parsed._replace(fragment=""))

    @staticmethod
    def _sort_order(url: str) -> str:
        fragment = urlparse(url).fragment.casefold()
        for value in ("new", "rating", "comments"):
            if value in fragment:
                return value
        # Source refreshes should encounter newest uploads before the safety cap.
        return "new"

    @staticmethod
    def _extract_config(webpage: str) -> dict[str, Any]:
        match = re.search(r"(?:window\s*\.\s*)?[A-Za-z_$][\w$]{0,40}\s*\.\s*conf\s*=", webpage)
        if not match:
            raise SourceAdapterError("Profile profile metadata was not found")
        start = match.end()
        while start < len(webpage) and webpage[start].isspace():
            start += 1
        try:
            value, _ = json.JSONDecoder().raw_decode(webpage, start)
        except json.JSONDecodeError as exc:
            raise SourceAdapterError("Profile returned malformed profile metadata") from exc
        if not isinstance(value, dict):
            raise SourceAdapterError("Profile returned invalid profile metadata")
        return value

    @staticmethod
    def _clean_text(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        cleaned = html.unescape(re.sub(r"<[^>]+>", " ", value))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or None

    @staticmethod
    def _number(value: Any) -> float | None:
        if isinstance(value, (int, float)):
            number = float(value)
            return number if math.isfinite(number) and number >= 0 else None
        if isinstance(value, str):
            try:
                number = float(value.strip())
                return number if math.isfinite(number) and number >= 0 else None
            except ValueError:
                return None
        return None

    def _canonical_profile_path(
        self, original_url: str, user: dict[str, Any]
    ) -> str:
        candidate = user.get("url")
        if isinstance(candidate, str) and candidate.strip():
            value = urljoin(self.profile.origin, candidate.strip())
            path = self._profile_path(value)
            if path:
                return path
        fallback = self._profile_path(original_url)
        if fallback:
            return fallback
        raise SourceAdapterError("Profile did not identify the requested profile")

    def _video_url(self, video: dict[str, Any], media_id: str) -> str:
        for key in ("url", "u"):
            candidate = video.get(key)
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            resolved = urljoin(self.profile.origin, candidate.strip())
            parsed = urlparse(resolved)
            if self.profile.matches_url(resolved) and parsed.path.lstrip("/").startswith(
                "video"
            ):
                return resolved
        slug = self._clean_text(video.get("eid")) or "_"
        separator = "" if media_id.isdecimal() else "."
        return f"{self.profile.origin}/video{separator}{media_id}/{quote(slug, safe='-._~')}"

    def _entry(
        self,
        video: dict[str, Any],
        *,
        creator_name: str,
        creator_id: str,
    ) -> dict[str, Any] | None:
        raw_id = video.get("id")
        if raw_id is None:
            return None
        media_id = str(raw_id).strip().casefold()
        if not media_id or not re.fullmatch(r"[0-9a-z]+", media_id):
            return None
        video_url = self._video_url(video, media_id)
        title = next(
            (
                clean
                for key in ("title", "tf", "name", "eid")
                if (clean := self._clean_text(video.get(key)))
            ),
            media_id,
        )
        entry: dict[str, Any] = {
            "_type": "url",
            "id": media_id,
            "title": title,
            "url": video_url,
            "webpage_url": video_url,
            "ie_key": self.extractor_key,
            "extractor": self.extractor,
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
        }
        for key in ("thumbnail", "thumb", "thumb_url", "image"):
            candidate = video.get(key)
            if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
                entry["thumbnail"] = candidate
                break
        duration = next(
            (
                parsed
                for key in ("duration", "duration_seconds", "length")
                if (parsed := self._number(video.get(key))) is not None
            ),
            None,
        )
        if duration is not None:
            entry["duration"] = duration
        upload_date = self._clean_text(video.get("upload_date"))
        if upload_date:
            entry["upload_date"] = upload_date.replace("-", "")
        return entry

    def _load_cookies(self, session: Any) -> None:
        load_cookie_file(session, self.cookie_file)

    def _get(self, session: Any, url: str) -> Any:
        try:
            response = safe_request(
                session, "get", url, allowed_host=self._is_allowed_host,
                site_name="Profile", timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to reach Profile: {exc}") from exc
        final_url = str(getattr(response, "url", url))
        if not self._is_allowed_host(urlparse(final_url).hostname):
            raise SourceAdapterError("Profile redirected the source to an unexpected site")
        status_code = int(getattr(response, "status_code", 0))
        if status_code >= 400:
            raise SourceAdapterError(f"Profile returned HTTP {status_code} for {url}")
        content = getattr(response, "content", b"")
        if len(content) > self._MAX_RESPONSE_BYTES:
            raise SourceAdapterError("Profile returned an unexpectedly large response")
        return response

    def _probe_sync(self, url: str, max_entries: int) -> AdaptedSource:
        with self._session_factory() as session:
            self._load_cookies(session)
            profile_response = self._get(session, self._without_fragment(url))
            config = self._extract_config(profile_response.text)
            data = config.get("data")
            user = data.get("user") if isinstance(data, dict) else None
            if not isinstance(user, dict):
                raise SourceAdapterError("Profile did not return a creator profile")

            creator_id = str(user.get("id_user") or user.get("username") or "").strip()
            creator_name = self._clean_text(user.get("display") or user.get("username"))
            if not creator_id or not creator_name:
                raise SourceAdapterError("Profile returned an incomplete creator profile")
            profile_path = self._canonical_profile_path(url, user)
            sort_order = self._sort_order(url)
            page_base = f"{self.profile.origin}/{profile_path}/videos/{sort_order}"
            entry_limit = max(1, max_entries)
            max_pages = max(1, math.ceil(entry_limit / self._PAGE_SIZE))
            entries: list[dict[str, Any]] = []
            seen: set[str] = set()
            invalid_entries = 0
            complete = False

            for page_number in range(max_pages):
                page_response = self._get(session, f"{page_base}/{page_number}")
                try:
                    page = page_response.json()
                except (TypeError, ValueError) as exc:
                    raise SourceAdapterError("Profile returned malformed video-list data") from exc
                if not isinstance(page, dict) or "videos" not in page:
                    raise SourceAdapterError("Profile returned an unexpected video-list response")
                videos = page["videos"]
                if not isinstance(videos, list):
                    raise SourceAdapterError("Profile returned an invalid video list")
                if not videos:
                    complete = True
                    break
                new_on_page = 0
                for video in videos:
                    if not isinstance(video, dict):
                        invalid_entries += 1
                        continue
                    entry = self._entry(
                        video,
                        creator_name=creator_name,
                        creator_id=creator_id,
                    )
                    if not entry:
                        invalid_entries += 1
                        continue
                    media_id = str(entry["id"])
                    if media_id in seen:
                        continue
                    seen.add(media_id)
                    entries.append(entry)
                    new_on_page += 1
                    if len(entries) >= entry_limit:
                        break
                if len(videos) < self._PAGE_SIZE and len(entries) < entry_limit:
                    complete = True
                    break
                if len(entries) >= entry_limit:
                    break
                if new_on_page == 0:
                    break
                self._sleeper(0.25)

            if invalid_entries and not entries:
                raise SourceAdapterError("Profile returned video entries without usable IDs")

            thumbnail = next(
                (
                    value
                    for key in ("profile_picture", "profile_picture_small")
                    if isinstance((value := user.get(key)), str)
                    and value.startswith(("http://", "https://"))
                ),
                None,
            )
            metadata: dict[str, Any] = {
                "_type": "playlist",
                "id": creator_id,
                "title": f"{creator_name} videos",
                "channel": creator_name,
                "uploader": creator_name,
                "channel_id": creator_id,
                "extractor": self.extractor,
                "extractor_key": f"{self.extractor_key}User",
                "webpage_url": url,
                "sort_order": sort_order,
            }
            if thumbnail:
                metadata["channel_thumbnail"] = thumbnail
            return AdaptedSource(
                url=url,
                kind="channel",
                metadata=metadata,
                entries=entries,
                complete=complete and invalid_entries == 0,
            )

    async def probe(self, url: str, max_entries: int) -> AdaptedSource:
        return await run_adapter_probe(self._probe_sync, url, max_entries)


class _VideoLinkParser(HTMLParser):
    """Collect video anchors and a pagination hint from a creator page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[dict[str, str | None]] = []
        self.next_url: str | None = None
        self._anchor: dict[str, Any] | None = None

    def _finish_anchor(self) -> None:
        if not self._anchor:
            return
        self.anchors.append(
            {
                "href": self._anchor["href"],
                "text": " ".join(self._anchor["text"]),
                "alt": self._anchor.get("alt"),
                "thumbnail": self._anchor.get("thumbnail"),
            }
        )
        self._anchor = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {key.casefold(): value for key, value in attrs}
        if tag.casefold() == "a" and values.get("href"):
            self._finish_anchor()
            self._anchor = {
                "href": values["href"],
                "text": [],
                "alt": None,
                "thumbnail": None,
            }
        elif tag.casefold() == "img" and self._anchor is not None:
            self._anchor["alt"] = values.get("alt") or self._anchor.get("alt")
            self._anchor["thumbnail"] = (
                values.get("data-jpg")
                or values.get("data-src")
                or values.get("src")
                or self._anchor.get("thumbnail")
            )
        elif tag.casefold() == "link" and values.get("href"):
            rel = str(values.get("rel") or "").casefold().split()
            if "next" in rel:
                self.next_url = values["href"]

    def handle_data(self, data: str) -> None:
        if self._anchor is not None and data.strip():
            self._anchor["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "a":
            self._finish_anchor()

    def close(self) -> None:
        super().close()
        self._finish_anchor()


class _PaginatedHTMLSourceAdapter(_ConfiguredAdapter):
    _MAX_RESPONSE_BYTES = 5_000_000
    _MAX_PAGES = 500
    site_name = "Source"
    extractor = "generic"
    extractor_key = "Generic"

    def __init__(
        self,
        *,
        profile: SourceProfile,
        cookie_file: Path | None = None,
        session_factory: Callable[[], Any] = requests.Session,
        sleeper: Callable[[float], None] = time.sleep,
        timeout_seconds: float = 30,
    ):
        self._bind(profile)
        self.cookie_file = cookie_file
        self._session_factory = session_factory
        self._sleeper = sleeper
        self.timeout_seconds = timeout_seconds

    def _source_details(self, url: str) -> tuple[str, str, str] | None:
        raise NotImplementedError

    def _is_source_page(self, url: str, creator_id: str) -> bool:
        raise NotImplementedError

    def _entry(
        self,
        anchor: dict[str, str | None],
        *,
        page_url: str,
        creator_name: str,
        creator_id: str,
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def supports(self, url: str) -> bool:
        return self._source_details(url) is not None

    def _load_cookies(self, session: Any) -> None:
        load_cookie_file(session, self.cookie_file)

    def _get(self, session: Any, url: str, creator_id: str) -> Any:
        try:
            response = safe_request(
                session, "get", url, allowed_host=self._is_allowed_host,
                site_name=self.site_name, timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to reach {self.site_name}: {exc}") from exc
        final_url = str(getattr(response, "url", url))
        if not self._is_allowed_host(urlparse(final_url).hostname):
            raise SourceAdapterError(
                f"{self.site_name} redirected the source to an unexpected site"
            )
        if not self._is_source_page(final_url, creator_id):
            raise SourceAdapterError(
                f"{self.site_name} did not return the requested profile"
            )
        status_code = int(getattr(response, "status_code", 0))
        if status_code >= 400:
            raise SourceAdapterError(
                f"{self.site_name} returned HTTP {status_code} for {url}"
            )
        content = getattr(response, "content", b"")
        if len(content) > self._MAX_RESPONSE_BYTES:
            raise SourceAdapterError(
                f"{self.site_name} returned an unexpectedly large response"
            )
        return response

    def _next_page(
        self,
        page_url: str,
        candidate: str | None,
        creator_id: str,
    ) -> str | None:
        if not candidate:
            return None
        next_url = urljoin(page_url, candidate)
        parsed = urlparse(next_url)
        if parsed.scheme not in {"http", "https"} or not self._is_allowed_host(
            parsed.hostname
        ):
            raise SourceAdapterError(
                f"{self.site_name} returned an unsafe pagination URL"
            )
        if not self._is_source_page(next_url, creator_id):
            raise SourceAdapterError(
                f"{self.site_name} returned pagination for another profile"
            )
        return urlunparse(parsed._replace(fragment=""))

    def _probe_sync(self, url: str, max_entries: int) -> AdaptedSource:
        details = self._source_details(url)
        if details is None:
            raise SourceAdapterError(f"{self.site_name} source URL is not supported")
        first_page, creator_name, creator_id = details
        entry_limit = max(1, max_entries)
        entries: list[dict[str, Any]] = []
        seen_entries: set[str] = set()
        visited_pages: set[str] = set()
        page_url: str | None = first_page
        complete = False

        with self._session_factory() as session:
            self._load_cookies(session)
            while (
                page_url
                and page_url not in visited_pages
                and len(visited_pages) < self._MAX_PAGES
                and len(entries) < entry_limit
            ):
                visited_pages.add(page_url)
                response = self._get(session, page_url, creator_id)
                parser = _VideoLinkParser()
                parser.feed(response.text)
                parser.close()
                new_on_page = 0
                for anchor in parser.anchors:
                    entry = self._entry(
                        anchor,
                        page_url=str(getattr(response, "url", page_url)),
                        creator_name=creator_name,
                        creator_id=creator_id,
                    )
                    if not entry:
                        continue
                    media_id = str(entry["id"])
                    if media_id in seen_entries:
                        continue
                    seen_entries.add(media_id)
                    entries.append(entry)
                    new_on_page += 1
                    if len(entries) >= entry_limit:
                        break
                if new_on_page and not parser.next_url and len(entries) < entry_limit:
                    complete = True
                if len(entries) >= entry_limit or new_on_page == 0:
                    break
                page_url = self._next_page(
                    str(getattr(response, "url", page_url)),
                    parser.next_url,
                    creator_id,
                )
                if page_url and page_url not in visited_pages:
                    self._sleeper(0.25)

        metadata: dict[str, Any] = {
            "_type": "playlist",
            "id": creator_id,
            "title": f"{creator_name} videos",
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
            "extractor": self.extractor,
            "extractor_key": self.extractor_key,
            "webpage_url": url,
        }
        return AdaptedSource(
            url=url, kind="channel", metadata=metadata, entries=entries,
            complete=complete,
        )

    async def probe(self, url: str, max_entries: int) -> AdaptedSource:
        return await run_adapter_probe(self._probe_sync, url, max_entries)


class UploadsSourceAdapter(_PaginatedHTMLSourceAdapter):
    """Expand HTML upload lists into individual entries."""

    site_name = "Uploads"
    extractor = "uploads"
    extractor_key = "Uploads"
    _PROFILE_RE = re.compile(
        r"^/profile/([^/]+)(?:/(?:uploaded-videos|videos))?(?:/\d+)?/?$",
        re.IGNORECASE,
    )
    _VIDEO_RE = re.compile(r"^/video-([A-Za-z0-9]+)/([^/]+)/?$", re.IGNORECASE)

    def _source_details(self, url: str) -> tuple[str, str, str] | None:
        if not self.profile.matches_url(url):
            return None
        parsed = urlparse(url)
        match = self._PROFILE_RE.fullmatch(parsed.path)
        if not match:
            return None
        creator_name = unquote(match.group(1))
        if creator_name in {".", ".."}:
            return None
        encoded = quote(creator_name, safe="-._~")
        return (
            f"{self.profile.origin}/profile/{encoded}/uploaded-videos/",
            creator_name,
            creator_name.casefold(),
        )

    def _is_source_page(self, url: str, creator_id: str) -> bool:
        parsed = urlparse(url)
        match = self._PROFILE_RE.fullmatch(parsed.path)
        return bool(
            self.profile.matches_url(url)
            and match
            and unquote(match.group(1)).casefold() == creator_id
            and "uploaded-videos" in parsed.path.casefold()
        )

    def _entry(
        self,
        anchor: dict[str, str | None],
        *,
        page_url: str,
        creator_name: str,
        creator_id: str,
    ) -> dict[str, Any] | None:
        href = anchor.get("href")
        if not href:
            return None
        video_url = urljoin(page_url, href)
        parsed = urlparse(video_url)
        match = self._VIDEO_RE.fullmatch(parsed.path)
        if not self.profile.matches_url(video_url) or not match:
            return None
        media_id, slug = match.groups()
        title = ProfileSourceAdapter._clean_text(anchor.get("alt")) or (
            ProfileSourceAdapter._clean_text(anchor.get("text"))
        ) or unquote(slug).replace("-", " ")
        canonical_url = urlunparse(parsed._replace(query="", fragment=""))
        entry: dict[str, Any] = {
            "_type": "url",
            "id": media_id,
            "title": title,
            "url": canonical_url,
            "webpage_url": canonical_url,
            "ie_key": self.extractor_key,
            "extractor": self.extractor,
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
        }
        thumbnail = anchor.get("thumbnail")
        if thumbnail:
            resolved = urljoin(page_url, thumbnail)
            if urlparse(resolved).scheme in {"http", "https"}:
                entry["thumbnail"] = resolved
        return entry


class DirectorySourceAdapter(_PaginatedHTMLSourceAdapter):
    """Expand a paginated directory of HTML5 entries."""

    site_name = "Directory"
    extractor = "html5"
    extractor_key = "HTML5"
    def _match_creator(self, path: str) -> re.Match[str] | None:
        return re.fullmatch(
            rf"^/{re.escape(self.profile.creator_path)}/([^/]+)(?:/\d+)?/?$",
            path,
            re.IGNORECASE,
        )

    _VIDEO_RE = re.compile(r"^/videos/(\d+)/([^/]+)/?$", re.IGNORECASE)

    def _source_details(self, url: str) -> tuple[str, str, str] | None:
        if not self.profile.matches_url(url):
            return None
        parsed = urlparse(url)
        match = self._match_creator(parsed.path)
        if not match:
            return None
        creator_id = unquote(match.group(1))
        if creator_id in {".", ".."}:
            return None
        encoded = quote(creator_id, safe="-._~")
        creator_name = creator_id.replace("-", " ")
        return (
            f"{self.profile.origin}/{self.profile.creator_path}/{encoded}/",
            creator_name,
            creator_id.casefold(),
        )

    def _is_source_page(self, url: str, creator_id: str) -> bool:
        parsed = urlparse(url)
        match = self._match_creator(parsed.path)
        return bool(
            self.profile.matches_url(url)
            and match
            and unquote(match.group(1)).casefold() == creator_id
        )

    def _entry(
        self,
        anchor: dict[str, str | None],
        *,
        page_url: str,
        creator_name: str,
        creator_id: str,
    ) -> dict[str, Any] | None:
        href = anchor.get("href")
        if not href:
            return None
        video_url = urljoin(page_url, href)
        parsed = urlparse(video_url)
        match = self._VIDEO_RE.fullmatch(parsed.path)
        if not self.profile.matches_url(video_url) or not match:
            return None
        _, slug = match.groups()
        # yt-dlp's generic HTML5 extractor uses the URL slug plus a one-based media index.
        media_id = f"{unquote(slug)}-1"
        title = ProfileSourceAdapter._clean_text(anchor.get("alt")) or (
            ProfileSourceAdapter._clean_text(anchor.get("text"))
        ) or unquote(slug).replace("-", " ")
        canonical_url = urlunparse(parsed._replace(query="", fragment=""))
        entry: dict[str, Any] = {
            "_type": "url",
            "id": media_id,
            "title": title,
            "url": canonical_url,
            "webpage_url": canonical_url,
            "extractor": self.extractor,
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
        }
        thumbnail = anchor.get("thumbnail")
        if thumbnail:
            resolved = urljoin(page_url, thumbnail)
            if urlparse(resolved).scheme in {"http", "https"}:
                entry["thumbnail"] = resolved
        return entry


class _GalleryPageParser(HTMLParser):
    """Collect album links and the downloadable videos on an album page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.album_urls: list[str] = []
        self.album_title_parts: list[str] = []
        self.creator_name_parts: list[str] = []
        self.creator_url: str | None = None
        self.creator_thumbnail: str | None = None
        self.media_sources: list[dict[str, str | None]] = []
        self.durations: list[str] = []
        self._capture: str | None = None
        self._video_poster: str | None = None
        self._inside_creator_icon = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag = tag.casefold()
        values = {key.casefold(): value for key, value in attrs}
        classes = set(str(values.get("class") or "").casefold().split())

        if tag == "a":
            if classes.intersection({"album-link", "album-title"}) and values.get("href"):
                self.album_urls.append(str(values["href"]))
            if str(values.get("id") or "").casefold() == "user_name":
                self._capture = "creator"
                self.creator_url = values.get("href")
            self._inside_creator_icon = (
                str(values.get("id") or "").casefold() == "user_icon"
            )
        elif tag == "h1" and "album-title-page" in classes:
            self._capture = "title"
        elif tag == "span" and "duration" in classes:
            self._capture = "duration"
        elif tag == "img" and self._inside_creator_icon:
            self.creator_thumbnail = values.get("src")
        elif tag == "video":
            self._video_poster = values.get("poster") or values.get("data-poster")
        elif tag == "source" and values.get("src"):
            media_type = str(values.get("type") or "").casefold()
            if not media_type or media_type == "video/mp4":
                self.media_sources.append(
                    {
                        "url": values["src"],
                        "poster": self._video_poster,
                        "resolution": values.get("res"),
                    }
                )

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if not value:
            return
        if self._capture == "title":
            self.album_title_parts.append(value)
        elif self._capture == "creator":
            self.creator_name_parts.append(value)
        elif self._capture == "duration":
            self.durations.append(value)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "a":
            self._inside_creator_icon = False
            if self._capture == "creator":
                self._capture = None
        elif tag == "h1" and self._capture == "title" or tag == "span" and self._capture == "duration":
            self._capture = None
        elif tag == "video":
            self._video_poster = None


class GallerySourceAdapter(_ConfiguredAdapter):
    """Expand searches or albums into referrer-protected entries."""

    extractor = "gallery"
    extractor_key = "Gallery"
    _MAX_RESPONSE_BYTES = 5_000_000
    _ALBUM_RE = re.compile(r"^/a/([A-Za-z0-9]+?)/?$", re.IGNORECASE)
    _MEDIA_RE = re.compile(
        r"^([A-Za-z0-9]+?)(?:_\d+p)?\.mp4$",
        re.IGNORECASE,
    )

    def __init__(
        self,
        *,
        profile: SourceProfile,
        cookie_file: Path | None = None,
        session_factory: Callable[[], Any] = requests.Session,
        sleeper: Callable[[float], None] = time.sleep,
        timeout_seconds: float = 30,
    ):
        self._bind(profile)
        self.cookie_file = cookie_file
        self._session_factory = session_factory
        self._sleeper = sleeper
        self.timeout_seconds = timeout_seconds

    def _source_details(self, url: str) -> tuple[str, str, str] | None:
        if not self.profile.matches_url(url):
            return None
        parsed = urlparse(url)
        album_match = self._ALBUM_RE.fullmatch(parsed.path)
        if album_match:
            album_id = album_match.group(1)
            return f"{self.profile.origin}/a/{album_id}", "album", album_id
        if parsed.path.rstrip("/").casefold() != "/search":
            return None
        parameters = parse_qs(parsed.query, keep_blank_values=True)
        query = parameters.get("q", [""])[-1].strip()
        if not query:
            return None
        order = parameters.get("o", [""])[-1].casefold()
        values = {"q": query}
        if order == "new":
            values["o"] = "new"
        canonical_url = f"{self.profile.origin}/search?{urlencode(values)}"
        source_id = f"search:{query.casefold()}:{values.get('o', 'hot')}"
        return canonical_url, "search", source_id

    def supports(self, url: str) -> bool:
        return self._source_details(url) is not None

    def _load_cookies(self, session: Any) -> None:
        load_cookie_file(session, self.cookie_file)

    def _get(self, session: Any, url: str, expected_kind: str, expected_id: str) -> Any:
        try:
            response = safe_request(
                session, "get", url, allowed_host=self._is_allowed_host,
                site_name="Gallery", timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to reach Gallery: {exc}") from exc
        final_url = str(getattr(response, "url", url))
        details = self._source_details(final_url)
        if not details or details[1:] != (expected_kind, expected_id):
            raise SourceAdapterError("Gallery redirected the source to an unexpected page")
        status_code = int(getattr(response, "status_code", 0))
        if status_code >= 400:
            raise SourceAdapterError(f"Gallery returned HTTP {status_code} for {url}")
        content = getattr(response, "content", b"")
        if len(content) > self._MAX_RESPONSE_BYTES:
            raise SourceAdapterError("Gallery returned an unexpectedly large response")
        return response

    def _album_id(self, url: str) -> str | None:
        parsed = urlparse(url)
        match = self._ALBUM_RE.fullmatch(parsed.path)
        if not self.profile.matches_url(url) or not match:
            return None
        return match.group(1)

    def _media_id(self, media_url: str) -> str | None:
        parsed = urlparse(media_url)
        if not self.profile.matches_url(media_url, media=True):
            return None
        match = self._MEDIA_RE.fullmatch(unquote(parsed.path.rsplit("/", 1)[-1]))
        return match.group(1) if match else None

    @staticmethod
    def _duration(value: str | None) -> float | None:
        if not value:
            return None
        pieces = value.strip().split(":")
        if not 2 <= len(pieces) <= 3 or not all(piece.isdecimal() for piece in pieces):
            return None
        total = 0
        for piece in pieces:
            total = total * 60 + int(piece)
        return float(total)

    def _album_entries(
        self,
        album_url: str,
        album_id: str,
        parser: _GalleryPageParser,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        album_title = ProfileSourceAdapter._clean_text(
            " ".join(parser.album_title_parts)
        ) or album_id
        creator_name = ProfileSourceAdapter._clean_text(
            " ".join(parser.creator_name_parts)
        ) or "Unknown Gallery uploader"
        creator_id = creator_name.casefold()
        if parser.creator_url:
            creator_path = unquote(urlparse(parser.creator_url).path).strip("/")
            if creator_path and "/" not in creator_path:
                creator_id = creator_path.casefold()

        selected: dict[str, dict[str, str | None]] = {}
        order: list[str] = []
        for media in parser.media_sources:
            media_url = urljoin(album_url, str(media.get("url") or ""))
            media_guid = self._media_id(media_url)
            if not media_guid:
                continue
            try:
                resolution = int(str(media.get("resolution") or "0"))
            except ValueError:
                resolution = 0
            current = selected.get(media_guid)
            if current is None:
                order.append(media_guid)
            else:
                try:
                    current_resolution = int(str(current.get("resolution") or "0"))
                except ValueError:
                    current_resolution = 0
                if current_resolution > resolution:
                    continue
            selected[media_guid] = {
                "url": media_url,
                "poster": media.get("poster"),
                "resolution": str(resolution),
            }

        entries: list[dict[str, Any]] = []
        count = len(order)
        for index, media_guid in enumerate(order, start=1):
            media = selected[media_guid]
            title = album_title if count == 1 else f"{album_title} ({index})"
            entry: dict[str, Any] = {
                "_type": "url",
                "id": f"{album_id}-{media_guid}",
                "title": title,
                "url": album_url,
                "webpage_url": album_url,
                "download_url": media["url"],
                "referer": album_url,
                "ie_key": self.extractor_key,
                "extractor": self.extractor,
                "channel": creator_name,
                "uploader": creator_name,
                "channel_id": creator_id,
                "uploader_id": creator_id,
                "album": album_title,
                "album_id": album_id,
            }
            duration = self._duration(
                parser.durations[index - 1] if index <= len(parser.durations) else None
            )
            if duration is not None:
                entry["duration"] = duration
            poster = media.get("poster")
            if poster:
                thumbnail = urljoin(album_url, poster)
                if self.profile.matches_url(thumbnail, media=True):
                    entry["thumbnail"] = thumbnail
            entries.append(entry)

        metadata: dict[str, Any] = {
            "_type": "playlist",
            "id": album_id,
            "title": album_title,
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
            "extractor": self.extractor,
            "extractor_key": f"{self.extractor_key}Album",
            "webpage_url": album_url,
        }
        if parser.creator_thumbnail:
            thumbnail = urljoin(album_url, parser.creator_thumbnail)
            if self.profile.matches_url(thumbnail, media=True):
                metadata["channel_thumbnail"] = thumbnail
        return metadata, entries

    def _read_album(
        self,
        session: Any,
        album_url: str,
        album_id: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        response = self._get(session, album_url, "album", album_id)
        parser = _GalleryPageParser()
        parser.feed(response.text)
        parser.close()
        return self._album_entries(album_url, album_id, parser)

    def _probe_sync(self, url: str, max_entries: int) -> AdaptedSource:
        details = self._source_details(url)
        if details is None:
            raise SourceAdapterError("Gallery source URL is not supported")
        canonical_url, source_type, source_id = details
        entry_limit = max(1, max_entries)

        with self._session_factory() as session:
            self._load_cookies(session)
            if source_type == "album":
                metadata, entries = self._read_album(session, canonical_url, source_id)
                return AdaptedSource(
                    url=canonical_url,
                    kind="playlist",
                    metadata=metadata,
                    entries=entries[:entry_limit],
                    complete=len(entries) <= entry_limit,
                )

            response = self._get(session, canonical_url, "search", source_id)
            parser = _GalleryPageParser()
            parser.feed(response.text)
            parser.close()
            album_urls: list[tuple[str, str]] = []
            seen_albums: set[str] = set()
            for candidate in parser.album_urls:
                album_url = urljoin(canonical_url, candidate)
                album_id = self._album_id(album_url)
                if not album_id or album_id in seen_albums:
                    continue
                seen_albums.add(album_id)
                album_urls.append((f"{self.profile.origin}/a/{album_id}", album_id))

            entries: list[dict[str, Any]] = []
            for album_url, album_id in album_urls:
                _, album_entries = self._read_album(session, album_url, album_id)
                entries.extend(album_entries[: entry_limit - len(entries)])
                if len(entries) >= entry_limit:
                    break
                self._sleeper(0.25)

        query = parse_qs(urlparse(canonical_url).query).get("q", [""])[-1]
        search_title = f"Gallery search: {query}"
        metadata = {
            "_type": "playlist",
            "id": source_id,
            "title": search_title,
            "channel": search_title,
            "uploader": search_title,
            "channel_id": source_id,
            "extractor": self.extractor,
            "extractor_key": f"{self.extractor_key}Search",
            "webpage_url": canonical_url,
        }
        return AdaptedSource(
            url=canonical_url,
            kind="playlist",
            metadata=metadata,
            entries=entries,
            # Search results are one page of a changing result set.
            complete=False,
        )

    async def probe(self, url: str, max_entries: int) -> AdaptedSource:
        return await run_adapter_probe(self._probe_sync, url, max_entries)


class _GroupPageParser(HTMLParser):
    """Collect group posts and authenticated video data from group pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.group_name_parts: list[str] = []
        self.group_id: str | None = None
        self.group_thumbnail: str | None = None
        self.posts: list[dict[str, str | None]] = []
        self.title: str | None = None
        self.description: str | None = None
        self.upload_date: str | None = None
        self.media_sources: list[dict[str, str | None]] = []
        self.login_required = False
        self._inside_group_name = False
        self._capture_group_name = False
        self._capture_post_text = False
        self._post_text_parts: list[str] = []
        self._post_anchor: dict[str, str | None] | None = None
        self._video_poster: str | None = None

    @staticmethod
    def _background_image(style: str | None) -> str | None:
        if not style:
            return None
        match = re.search(
            r"background-image\s*:\s*url\(\s*(['\"]?)(.*?)\1\s*\)",
            style,
            re.IGNORECASE,
        )
        return match.group(2) if match else None

    def _finish_post_anchor(self) -> None:
        if self._post_anchor:
            self.posts.append(self._post_anchor)
        self._post_anchor = None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag = tag.casefold()
        values = {key.casefold(): value for key, value in attrs}
        classes = set(str(values.get("class") or "").casefold().split())

        if tag == "meta":
            property_name = str(values.get("property") or "").casefold()
            if property_name == "og:title" and values.get("content"):
                self.title = values["content"]
            elif property_name == "og:description" and values.get("content"):
                self.description = values["content"]
        elif tag == "div":
            if "profile-name-wrapper" in classes:
                self._inside_group_name = True
            if "post-text-plain" in classes:
                self._capture_post_text = True
            if "video-auth-overlay" in classes:
                self.login_required = True
        elif tag == "a":
            if self._inside_group_name:
                self._capture_group_name = True
            if "pg_video" in classes and values.get("href"):
                self._finish_post_anchor()
                self._post_anchor = {
                    "url": values["href"],
                    "thumbnail": None,
                    "alt": None,
                }
            if "js_moment" in classes and values.get("data-time"):
                self.upload_date = values["data-time"]
        elif tag == "img":
            if "js_show-avatar-buttons" in classes and values.get("src"):
                self.group_thumbnail = values["src"]
            if self._post_anchor is not None:
                self._post_anchor["thumbnail"] = (
                    values.get("data-src")
                    or values.get("src")
                    or self._post_anchor.get("thumbnail")
                )
                self._post_anchor["alt"] = values.get("alt")
        elif tag == "video":
            self._video_poster = values.get("poster") or values.get("data-poster")

        if values.get("data-get") == "videos" and values.get("data-id"):
            self.group_id = values["data-id"]

        direct_url = values.get("data-src")
        direct_path = urlparse(str(direct_url or "")).path.casefold()
        if direct_url and (
            direct_path.endswith(".mp4") or direct_path == "/video/play"
        ):
            self.media_sources.append(
                {
                    "url": direct_url,
                    "poster": values.get("data-poster")
                    or self._background_image(values.get("style")),
                    "duration": values.get("data-length"),
                }
            )
        elif tag == "source" and values.get("src"):
            media_type = str(values.get("type") or "").casefold()
            if not media_type or media_type == "video/mp4":
                self.media_sources.append(
                    {
                        "url": values["src"],
                        "poster": self._video_poster,
                        "duration": None,
                    }
                )

        if self._post_anchor is not None:
            background = self._background_image(values.get("style"))
            if background:
                self._post_anchor["thumbnail"] = background
            label = values.get("aria-label") or values.get("title")
            if label:
                self._post_anchor["alt"] = label

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if not value:
            return
        if self._capture_group_name:
            self.group_name_parts.append(value)
        if self._capture_post_text:
            self._post_text_parts.append(value)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "a":
            if self._post_anchor is not None:
                self._finish_post_anchor()
            self._capture_group_name = False
        elif tag == "div":
            if self._capture_post_text:
                self._capture_post_text = False
            if self._inside_group_name:
                self._inside_group_name = False
        elif tag == "video":
            self._video_poster = None

    def close(self) -> None:
        super().close()
        self._finish_post_anchor()
        post_text = ProfileSourceAdapter._clean_text(" ".join(self._post_text_parts))
        if post_text:
            self.description = post_text


class GroupSourceAdapter(_ConfiguredAdapter):
    """Expand group galleries using an authenticated session."""

    extractor = "group"
    extractor_key = "Group"
    _MAX_RESPONSE_BYTES = 5_000_000
    _MAX_PAGES = 500
    _GROUP_RE = re.compile(r"^/groups/([^/]+)/videos/?$", re.IGNORECASE)
    _POST_RE = re.compile(r"^/posts/([A-Za-z0-9]+?)/?$", re.IGNORECASE)

    def __init__(
        self,
        *,
        profile: SourceProfile,
        cookie_file: Path | None = None,
        fallback_cookie_files: tuple[Path, ...] = (),
        session_factory: Callable[[], Any] = requests.Session,
        sleeper: Callable[[float], None] = time.sleep,
        timeout_seconds: float = 30,
    ):
        self._bind(profile)
        self.cookie_file = cookie_file
        self._load_url = f"{profile.origin}/includes/ajax/data/load.php"
        self.fallback_cookie_files = fallback_cookie_files
        self._session_factory = session_factory
        self._sleeper = sleeper
        self.timeout_seconds = timeout_seconds

    def _source_details(self, url: str) -> tuple[str, str] | None:
        if not self.profile.matches_url(url):
            return None
        parsed = urlparse(url)
        match = self._GROUP_RE.fullmatch(parsed.path)
        if not match:
            return None
        group_slug = unquote(match.group(1))
        if group_slug in {".", ".."}:
            return None
        encoded_slug = quote(group_slug, safe="-._~")
        return f"{self.profile.origin}/groups/{encoded_slug}/videos", group_slug.casefold()

    def supports(self, url: str) -> bool:
        return self._source_details(url) is not None

    def has_login_cookies(self, cookie_file: Path | None) -> bool:
        if not cookie_file or not cookie_file.is_file():
            return False
        jar = http.cookiejar.MozillaCookieJar(str(cookie_file))
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            return False
        names = {
            cookie.name
            for cookie in jar
            if self._is_allowed_host(cookie.domain.lstrip(".")) and not cookie.is_expired()
        }
        return {"c_user", "xs"} <= names

    @staticmethod
    def _load_cookies(session: Any, cookie_file: Path | None) -> None:
        load_cookie_file(session, cookie_file)

    def _validate_response(self, response: Any, requested_url: str) -> Any:
        status_code = int(getattr(response, "status_code", 0))
        if status_code in {401, 403}:
            raise GroupLoginRequiredError(
                "Group requires login; retrying the saved login session failed"
            )
        if status_code >= 400:
            raise SourceAdapterError(
                f"Group returned HTTP {status_code} for {requested_url}"
            )
        content = getattr(response, "content", b"")
        if len(content) > self._MAX_RESPONSE_BYTES:
            raise SourceAdapterError("Group returned an unexpectedly large response")
        return response

    def _get_group(self, session: Any, url: str, group_slug: str) -> Any:
        try:
            response = safe_request(
                session, "get", url, allowed_host=self._is_allowed_host,
                site_name="Group", timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to reach Group: {exc}") from exc
        final_url = str(getattr(response, "url", url))
        if urlparse(final_url).path.casefold().rstrip("/") == "/signin":
            raise GroupLoginRequiredError(
                "Group requires login; the saved login session was rejected"
            )
        details = self._source_details(final_url)
        if not details or details[1] != group_slug:
            raise SourceAdapterError(
                "Group redirected the source to an unexpected page"
            )
        return self._validate_response(response, url)

    def _get_post(self, session: Any, url: str) -> Any:
        try:
            response = safe_request(
                session, "get", url, allowed_host=self._is_allowed_host,
                site_name="Group", timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to reach Group: {exc}") from exc
        final_url = str(getattr(response, "url", url))
        parsed = urlparse(final_url)
        if parsed.path.casefold().rstrip("/") == "/signin":
            raise GroupLoginRequiredError(
                "Group requires login; the saved login session was rejected"
            )
        if not self.profile.matches_url(final_url) or not self._POST_RE.fullmatch(
            parsed.path
        ):
            raise SourceAdapterError(
                "Group redirected a video post to an unexpected page"
            )
        return self._validate_response(response, url)

    def _load_more(self, session: Any, source_url: str, group_id: str, offset: int) -> str | None:
        try:
            response = safe_request(
                session, "post", self._load_url,
                allowed_host=self._is_allowed_host, site_name="Group",
                timeout_seconds=self.timeout_seconds,
                max_response_bytes=self._MAX_RESPONSE_BYTES,
                data={
                    "get": "videos",
                    "type": "group",
                    "id": group_id,
                    "offset": str(offset),
                    "premfeed": "0",
                    "time": "-1",
                },
                headers={
                    "Referer": source_url,
                    "X-Requested-With": "XMLHttpRequest",
                },
            )
        except SourceAdapterError:
            raise
        except Exception as exc:
            raise SourceAdapterError(f"Unable to paginate Group: {exc}") from exc
        final_url = str(getattr(response, "url", self._load_url))
        if final_url != self._load_url:
            raise SourceAdapterError(
                "Group redirected pagination to an unexpected page"
            )
        self._validate_response(response, self._load_url)
        try:
            payload = response.json()
        except (TypeError, ValueError) as exc:
            raise SourceAdapterError("Group returned malformed pagination data") from exc
        if payload in (None, []):
            return None
        if not isinstance(payload, dict):
            raise SourceAdapterError("Group returned invalid pagination data")
        callback = payload.get("callback")
        if isinstance(callback, str) and "modal-login" in callback:
            raise GroupLoginRequiredError(
                "Group requires login; the saved login session was rejected"
            )
        data = payload.get("data")
        return data if isinstance(data, str) and data.strip() else None

    def _post_id(self, url: str) -> str | None:
        parsed = urlparse(url)
        match = self._POST_RE.fullmatch(parsed.path)
        if not self.profile.matches_url(url) or not match:
            return None
        return match.group(1)

    def _media_url(self, post_url: str, candidate: str | None) -> str | None:
        if not candidate:
            return None
        media_url = urljoin(post_url, candidate)
        parsed = urlparse(media_url)
        if not self.profile.matches_url(media_url, media=True):
            return None
        if parsed.path.casefold() == "/video/play" and self._is_allowed_host(
            parsed.hostname
        ):
            encoded_path = parse_qs(parsed.query).get("src", [""])[-1]
            try:
                padding = "=" * (-len(encoded_path) % 4)
                decoded_path = base64.b64decode(
                    encoded_path + padding,
                    validate=True,
                ).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                return None
            if not re.fullmatch(
                r"videos/\d{4}/\d{2}/[A-Za-z0-9_.-]+\.mp4",
                decoded_path,
                re.IGNORECASE,
            ):
                return None
            return f"https://{self.profile.media_host or self.profile.host}/uploads/{decoded_path}"
        if not parsed.path.casefold().endswith(".mp4"):
            return None
        return media_url

    @staticmethod
    def _upload_date(value: str | None) -> str | None:
        if not value:
            return None
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})", value.strip())
        return "".join(match.groups()) if match else None

    @staticmethod
    def _duration(value: str | None) -> float | None:
        if not value:
            return None
        try:
            duration = float(value)
        except ValueError:
            return None
        return duration if duration >= 0 else None

    def _post_entries(
        self,
        *,
        post_url: str,
        post_id: str,
        post_hint: dict[str, str | None],
        parser: _GroupPageParser,
        creator_name: str,
        creator_id: str,
    ) -> list[dict[str, Any]]:
        title = ProfileSourceAdapter._clean_text(parser.title)
        if title:
            title = re.sub(
                r"\s+-\s+post\s+(?:№|#)?\s*[A-Za-z0-9]+\s*$",
                "",
                title,
                flags=re.IGNORECASE,
            )
        if not title:
            title = ProfileSourceAdapter._clean_text(post_hint.get("alt")) or f"Post {post_id}"
        description = ProfileSourceAdapter._clean_text(parser.description)
        upload_date = self._upload_date(parser.upload_date)

        selected: dict[str, dict[str, str | None]] = {}
        for index, media in enumerate(parser.media_sources, start=1):
            media_url = self._media_url(post_url, media.get("url"))
            if not media_url:
                continue
            filename = unquote(urlparse(media_url).path.rsplit("/", 1)[-1])
            media_key = re.sub(r"\.mp4$", "", filename, flags=re.IGNORECASE) or str(index)
            selected.setdefault(media_key, media | {"url": media_url})

        entries: list[dict[str, Any]] = []
        count = len(selected)
        for index, (media_key, media) in enumerate(selected.items(), start=1):
            media_title = title if count == 1 else f"{title} ({index})"
            media_id = post_id if count == 1 else f"{post_id}-{media_key}"
            entry: dict[str, Any] = {
                "_type": "url",
                "id": media_id,
                "title": media_title,
                "url": post_url,
                "webpage_url": post_url,
                "download_url": media["url"],
                "referer": post_url,
                "ie_key": self.extractor_key,
                "extractor": self.extractor,
                "channel": creator_name,
                "uploader": creator_name,
                "channel_id": creator_id,
                "uploader_id": creator_id,
            }
            if description:
                entry["description"] = description
            if upload_date:
                entry["upload_date"] = upload_date
            duration = self._duration(media.get("duration"))
            if duration is not None:
                entry["duration"] = duration
            thumbnail = media.get("poster") or post_hint.get("thumbnail")
            if thumbnail:
                resolved_thumbnail = urljoin(post_url, thumbnail)
                if self.profile.matches_url(resolved_thumbnail, media=True):
                    entry["thumbnail"] = resolved_thumbnail
            entries.append(entry)
        return entries

    def _probe_once(
        self,
        url: str,
        max_entries: int,
        cookie_file: Path | None,
    ) -> AdaptedSource:
        details = self._source_details(url)
        if details is None:
            raise SourceAdapterError("Group source URL is not supported")
        source_url, group_slug = details
        entry_limit = max(1, max_entries)
        entries: list[dict[str, Any]] = []
        post_queue: list[dict[str, str | None]] = []
        seen_posts: set[str] = set()

        with self._session_factory() as session:
            self._load_cookies(session, cookie_file)
            response = self._get_group(session, source_url, group_slug)
            group_parser = _GroupPageParser()
            group_parser.feed(response.text)
            group_parser.close()
            if group_parser.login_required:
                raise GroupLoginRequiredError(
                    "Group requires login; the saved login session was rejected"
                )
            creator_name = ProfileSourceAdapter._clean_text(
                " ".join(group_parser.group_name_parts)
            ) or group_slug
            creator_id = group_slug
            group_id = str(group_parser.group_id or "").strip()
            if not group_id:
                if group_parser.posts:
                    raise SourceAdapterError("Group did not identify the requested group")
                # Empty group galleries omit the load-more element that normally
                # carries the numeric group ID. Keep the group as a refreshable
                # zero-video source; once a post appears, the next sync obtains
                # the numeric ID from the normal gallery markup.
                group_id = group_slug
            post_queue.extend(group_parser.posts)
            offset = 1
            reached_end = not group_parser.posts and group_parser.group_id is None

            while len(entries) < entry_limit:
                if not post_queue:
                    if reached_end or offset > self._MAX_PAGES:
                        break
                    page_html = self._load_more(session, source_url, group_id, offset)
                    offset += 1
                    if not page_html:
                        reached_end = True
                        continue
                    page_parser = _GroupPageParser()
                    page_parser.feed(page_html)
                    page_parser.close()
                    post_queue.extend(page_parser.posts)
                    if not page_parser.posts:
                        reached_end = True
                        continue

                post_hint = post_queue.pop(0)
                candidate_url = urljoin(source_url, str(post_hint.get("url") or ""))
                post_id = self._post_id(candidate_url)
                if not post_id or post_id in seen_posts:
                    continue
                seen_posts.add(post_id)
                post_response = self._get_post(session, candidate_url)
                post_parser = _GroupPageParser()
                post_parser.feed(post_response.text)
                post_parser.close()
                post_entries = self._post_entries(
                    post_url=candidate_url,
                    post_id=post_id,
                    post_hint=post_hint,
                    parser=post_parser,
                    creator_name=creator_name,
                    creator_id=creator_id,
                )
                if post_parser.login_required and not post_entries:
                    raise GroupLoginRequiredError(
                        "Group requires login; the saved login session was rejected"
                    )
                entries.extend(post_entries[: entry_limit - len(entries)])
                if len(entries) < entry_limit:
                    self._sleeper(0.25)

        metadata: dict[str, Any] = {
            "_type": "playlist",
            "id": group_id,
            "title": f"{creator_name} videos",
            "channel": creator_name,
            "uploader": creator_name,
            "channel_id": creator_id,
            "extractor": self.extractor,
            "extractor_key": f"{self.extractor_key}Group",
            "webpage_url": source_url,
        }
        if group_parser.group_thumbnail:
            thumbnail = urljoin(source_url, group_parser.group_thumbnail)
            if self.profile.matches_url(thumbnail, media=True):
                metadata["channel_thumbnail"] = thumbnail
        return AdaptedSource(
            url=source_url,
            kind="channel",
            metadata=metadata,
            entries=entries,
            complete=reached_end and not post_queue and len(entries) < entry_limit,
        )

    def _probe_sync(self, url: str, max_entries: int) -> AdaptedSource:
        candidates: list[Path | None] = []
        for candidate in (self.cookie_file, *self.fallback_cookie_files):
            if candidate is not None and candidate.is_file() and candidate not in candidates:
                candidates.append(candidate)
        if not candidates:
            candidates.append(None)

        last_login_error: GroupLoginRequiredError | None = None
        for cookie_file in candidates:
            try:
                return self._probe_once(url, max_entries, cookie_file)
            except GroupLoginRequiredError as exc:
                last_login_error = exc
        assert last_login_error is not None
        raise last_login_error

    async def probe(self, url: str, max_entries: int) -> AdaptedSource:
        return await run_adapter_probe(self._probe_sync, url, max_entries)
