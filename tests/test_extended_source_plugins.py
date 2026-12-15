from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Self

import pytest
from sample_profiles import SAMPLE_PROFILES

from dwnshelf.config import Config
from dwnshelf.db import Database
from dwnshelf.plugins.base import AdaptedSource, SourceAdapterError
from dwnshelf.plugins.bundled.extended_sources.adapters import (
    DirectorySourceAdapter,
    GallerySourceAdapter,
    GroupSourceAdapter,
    ProfileSourceAdapter,
    UploadsSourceAdapter,
)
from dwnshelf.service import DwnshelfService
from dwnshelf.ytdlp import YtDlpClient


@pytest.fixture(autouse=True)
def mock_adapter_dns(monkeypatch) -> None:
    # The fixture sessions below never open a socket. DNS/network policy is
    # exercised separately in test_plugin_network.py.
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)


class FakeResponse:
    def __init__(
        self,
        url: str,
        *,
        text: str = "",
        json_value: Any = None,
        status_code: int = 200,
    ):
        self.url = url
        self.text = text
        self.content = text.encode() if text else json.dumps(json_value).encode()
        self.status_code = status_code
        self._json_value = json_value

    def json(self) -> Any:
        return self._json_value


class FakeCookies:
    def __init__(self) -> None:
        self.values: list[tuple[str, str, str | None, str | None]] = []

    def set(
        self,
        name: str,
        value: str,
        *,
        domain: str | None = None,
        path: str | None = None,
    ) -> None:
        self.values.append((name, value, domain, path))

    def update(self, jar) -> None:
        for cookie in jar:
            self.values.append((cookie.name, cookie.value, cookie.domain, cookie.path))


class FakeSession:
    def __init__(
        self,
        responses: dict[str, FakeResponse],
        post_responses: dict[str, FakeResponse] | None = None,
    ):
        self.responses = responses
        self.post_responses = post_responses or {}
        self.requests: list[str] = []
        self.cookies = FakeCookies()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get(self, url: str, *, impersonate: str, timeout: float, **kwargs) -> FakeResponse:
        assert impersonate == "chrome"
        assert timeout == 30
        assert kwargs["allow_redirects"] is False
        self.requests.append(url)
        return self.responses[url]

    def post(
        self,
        url: str,
        *,
        data: dict[str, str],
        headers: dict[str, str],
        impersonate: str,
        timeout: float,
        **kwargs,
    ) -> FakeResponse:
        assert impersonate == "chrome"
        assert timeout == 30
        assert kwargs["allow_redirects"] is False
        assert headers["X-Requested-With"] == "XMLHttpRequest"
        key = f"{url}?offset={data['offset']}"
        self.requests.append(key)
        return self.post_responses[key]


def profile_page(
    *,
    path: str = "/profiles/alice",
    user_id: int = 123,
    name: str = "Alice",
) -> str:
    config = {
        "data": {
            "action": "profile",
            "user": {
                "id_user": user_id,
                "username": "alice",
                "display": name,
                "url": path,
                "profile_picture": "https://profile.example/alice.jpg",
            },
        }
    }
    return f"<html><script>window.site.conf = {json.dumps(config)};</script></html>"


def test_gallery_unknown_sort_uses_the_canonical_search_identity() -> None:
    original = GallerySourceAdapter(profile=SAMPLE_PROFILES.gallery)._source_details("https://www.gallery.example/search?q=alice&o=unknown")
    assert original is not None
    canonical = GallerySourceAdapter(profile=SAMPLE_PROFILES.gallery)._source_details(original[0])
    assert original == canonical


@pytest.mark.parametrize(
    "url",
    [
        "https://www.profiles.example/profiles/alice",
        "https://www.profiles.example/channels/alice#_tabVideos,new",
        "https://www.profiles.example/studios/alice",
        "https://www.profiles.example/publishers/alice",
        "https://www.profiles.example/teams/alice",
        "https://www.profiles.example/authors/alice",
        "https://www.profiles.example/alice",
    ],
)
def test_profile_adapter_matches_creator_urls(url: str) -> None:
    assert ProfileSourceAdapter(profile=SAMPLE_PROFILES.profile).supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.profiles.example/",
        "https://www.profiles.example/video.abc123/example",
        "https://www.profiles.example/embedframe/123",
        "https://www.profiles.example/profiles/alice#clips/a/abc123",
        "https://example.com/profiles/alice",
    ],
)
def test_profile_adapter_leaves_non_creator_urls_to_ytdlp(url: str) -> None:
    assert not ProfileSourceAdapter(profile=SAMPLE_PROFILES.profile).supports(url)


async def test_profile_adapter_pages_and_normalizes_video_entries() -> None:
    source_url = "https://www.profiles.example/profiles/alice"
    page_zero = [
        {"id": index, "eid": f"clip-{index}", "tf": f"<b>Clip {index}</b>"}
        for index in range(1, 37)
    ]
    page_one = [
        {
            "id": "ucuvbkfda4e",
            "eid": "new-clip",
            "tf": "Newest &amp; final clip",
            "u": "/video.ucuvbkfda4e/new-clip",
            "duration": 42,
            "thumb_url": "https://thumb.example/final.jpg",
        }
    ]
    responses = {
        source_url: FakeResponse(source_url, text=profile_page()),
        f"{source_url}/videos/new/0": FakeResponse(
            f"{source_url}/videos/new/0", json_value={"videos": page_zero}
        ),
        f"{source_url}/videos/new/1": FakeResponse(
            f"{source_url}/videos/new/1", json_value={"videos": page_one}
        ),
    }
    session = FakeSession(responses)
    adapter = ProfileSourceAdapter(
        profile=SAMPLE_PROFILES.profile,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 100)

    assert result.kind == "channel"
    assert result.metadata["channel"] == "Alice"
    assert result.metadata["channel_id"] == "123"
    assert result.metadata["extractor"] == "profile"
    assert len(result.entries) == 37
    assert result.entries[0]["title"] == "Clip 1"
    assert result.entries[0]["webpage_url"] == "https://www.profiles.example/video1/clip-1"
    assert result.entries[-1]["title"] == "Newest & final clip"
    assert result.entries[-1]["webpage_url"] == (
        "https://www.profiles.example/video.ucuvbkfda4e/new-clip"
    )
    assert result.entries[-1]["duration"] == 42
    assert result.entries[-1]["thumbnail"] == "https://thumb.example/final.jpg"
    assert session.requests == [
        source_url,
        f"{source_url}/videos/new/0",
        f"{source_url}/videos/new/1",
    ]


async def test_profile_adapter_uses_canonical_profile_path_for_bare_user() -> None:
    source_url = "https://www.profiles.example/alice"
    page_url = "https://www.profiles.example/profiles/alice/videos/new/0"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url, text=profile_page(path="/profiles/alice")
            ),
            page_url: FakeResponse(page_url, json_value={"videos": []}),
        }
    )
    adapter = ProfileSourceAdapter(profile=SAMPLE_PROFILES.profile, session_factory=lambda: session)

    result = await adapter.probe(source_url, 100)

    assert result.entries == []
    assert session.requests == [source_url, page_url]


async def test_profile_adapter_rejects_unexpected_listing_response() -> None:
    source_url = "https://www.profiles.example/profiles/alice"
    page_url = f"{source_url}/videos/new/0"
    session = FakeSession(
        {
            source_url: FakeResponse(source_url, text=profile_page()),
            page_url: FakeResponse(page_url, json_value={"error": "changed schema"}),
        }
    )
    adapter = ProfileSourceAdapter(profile=SAMPLE_PROFILES.profile, session_factory=lambda: session)

    with pytest.raises(SourceAdapterError, match="unexpected video-list response"):
        await adapter.probe(source_url, 100)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.uploads.example/profile/alice/",
        "https://www.uploads.example/profile/alice/videos/",
        "https://www.uploads.example/profile/alice/uploaded-videos/",
        "https://www.uploads.example/profile/alice/uploaded-videos/2/",
    ],
)
def test_uploads_adapter_matches_profile_urls(url: str) -> None:
    assert UploadsSourceAdapter(profile=SAMPLE_PROFILES.uploads).supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.uploads.example/video-AbC123/first-clip/",
        "https://www.uploads.example/cat/demo/",
        "https://example.com/profile/alice/",
    ],
)
def test_uploads_adapter_leaves_non_profile_urls_to_ytdlp(url: str) -> None:
    assert not UploadsSourceAdapter(profile=SAMPLE_PROFILES.uploads).supports(url)


async def test_uploads_adapter_canonicalizes_pages_and_follows_pagination() -> None:
    source_url = "https://www.uploads.example/profile/Alice/videos/"
    page_one = "https://www.uploads.example/profile/Alice/uploaded-videos/"
    page_two = "https://www.uploads.example/profile/Alice/uploaded-videos/2/"
    session = FakeSession(
        {
            page_one: FakeResponse(
                page_one,
                text="""
                    <link href="/profile/Alice/uploaded-videos/2/" rel="next">
                    <a href="/video-AbC123/first-clip/">
                      <img data-src="https://thumb.example/first.jpg"
                           alt="First &amp; clip">
                    </a>
                    <a href="/video-AbC123/first-clip/">duplicate</a>
                """,
            ),
            page_two: FakeResponse(
                page_two,
                text='<a href="/video-Z9Y8/second-clip/">Second clip</a>',
            ),
        }
    )
    adapter = UploadsSourceAdapter(
        profile=SAMPLE_PROFILES.uploads,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 100)

    assert result.kind == "channel"
    assert result.metadata["extractor"] == "uploads"
    assert result.metadata["channel"] == "Alice"
    assert [entry["id"] for entry in result.entries] == ["AbC123", "Z9Y8"]
    assert result.entries[0]["title"] == "First & clip"
    assert result.entries[0]["thumbnail"] == "https://thumb.example/first.jpg"
    assert result.entries[1]["webpage_url"] == (
        "https://www.uploads.example/video-Z9Y8/second-clip/"
    )
    assert session.requests == [page_one, page_two]


@pytest.mark.parametrize(
    "url",
    [
        "https://directory.example/creators/alice/",
        "https://www.directory.example/creators/alice/2/",
    ],
)
def test_directory_adapter_matches_performer_urls(url: str) -> None:
    assert DirectorySourceAdapter(profile=SAMPLE_PROFILES.directory).supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://directory.example/videos/123/first-clip/",
        "https://directory.example/channels/alice/",
        "https://example.com/creators/alice/",
    ],
)
def test_directory_adapter_leaves_non_performer_urls_to_ytdlp(url: str) -> None:
    assert not DirectorySourceAdapter(profile=SAMPLE_PROFILES.directory).supports(url)


async def test_directory_adapter_uses_html5_ids_and_safe_pagination() -> None:
    source_url = "https://directory.example/creators/Cedar-Studio/"
    page_two = "https://directory.example/creators/Cedar-Studio/2/"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <link href="/creators/Cedar-Studio/2/" rel="next">
                    <a href="/videos/123/first-clip/">
                      <img data-jpg="https://thumb.example/first.jpg" alt="First clip">
                    </a>
                """,
            ),
            page_two: FakeResponse(
                page_two,
                text='<a href="/videos/456/second-clip/">Second clip</a>',
            ),
        }
    )
    adapter = DirectorySourceAdapter(
        profile=SAMPLE_PROFILES.directory,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 100)

    assert result.kind == "channel"
    assert result.metadata["extractor"] == "html5"
    assert result.metadata["channel"] == "Cedar Studio"
    assert [entry["id"] for entry in result.entries] == [
        "first-clip-1",
        "second-clip-1",
    ]
    assert all(entry["extractor"] == "html5" for entry in result.entries)
    assert result.entries[0]["thumbnail"] == "https://thumb.example/first.jpg"
    assert session.requests == [source_url, page_two]


async def test_html_source_adapter_rejects_cross_site_pagination() -> None:
    source_url = "https://directory.example/creators/alice/"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <link href="https://example.com/creators/alice/2/" rel="next">
                    <a href="/videos/123/first-clip/">First clip</a>
                """,
            ),
        }
    )
    adapter = DirectorySourceAdapter(profile=SAMPLE_PROFILES.directory, session_factory=lambda: session)

    with pytest.raises(SourceAdapterError, match="unsafe pagination URL"):
        await adapter.probe(source_url, 100)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.gallery.example/search?q=sample+studio",
        "https://gallery.example/search/?q=sample%20studio&o=new",
        "https://www.gallery.example/a/Demo123X",
        "https://gallery.example/a/Demo123X/",
    ],
)
def test_gallery_adapter_matches_searches_and_albums(url: str) -> None:
    assert GallerySourceAdapter(profile=SAMPLE_PROFILES.gallery).supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.gallery.example/search",
        "https://www.gallery.example/explore",
        "https://www.gallery.example/some-user",
        "https://v22.gallery.example/123/Album/clip_720p.mp4",
        "https://example.com/search?q=sample+studio",
    ],
)
def test_gallery_adapter_leaves_other_urls_to_ytdlp(url: str) -> None:
    assert not GallerySourceAdapter(profile=SAMPLE_PROFILES.gallery).supports(url)


async def test_gallery_adapter_expands_search_albums_and_deduplicates_media() -> None:
    source_url = "https://www.gallery.example/search?q=sample+studio"
    first_album = "https://www.gallery.example/a/AlbumOne"
    second_album = "https://www.gallery.example/a/AlbumTwo"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <a class="album-link" href="/a/AlbumOne"><img src="one.jpg"></a>
                    <a class="album-title" href="/a/AlbumOne">First</a>
                    <a class="album-link" href="https://www.gallery.example/a/AlbumTwo">Second</a>
                    <a class="album-link" href="https://example.com/a/Unsafe">Unsafe</a>
                """,
            ),
            first_album: FakeResponse(
                first_album,
                text="""
                    <h1 class="album-title-page">First &amp; album</h1>
                    <a id="user_icon" href="/Alice"><img src="https://avatar.gallery.example/a.jpg"></a>
                    <a id="user_name" href="/Alice">Alice</a>
                    <video poster="https://s1.gallery.example/1/AlbumOne/clipOne.jpg">
                      <source src="https://v1.gallery.example/1/AlbumOne/clipOne_480p.mp4"
                              type="video/mp4" res="480">
                    </video>
                    <video data-poster="https://s1.gallery.example/1/AlbumOne/clipOne.jpg">
                      <source src="https://v1.gallery.example/1/AlbumOne/clipOne_720p.mp4"
                              type="video/mp4" res="720">
                    </video>
                    <span class="duration">01:02</span>
                    <source src="https://evil.example/clip_1080p.mp4" type="video/mp4">
                """,
            ),
            second_album: FakeResponse(
                second_album,
                text="""
                    <h1 class="album-title-page">Second album</h1>
                    <a id="user_name" href="/Bob">Bob</a>
                    <video poster="https://s2.gallery.example/2/AlbumTwo/clipTwo.jpg">
                      <source src="https://v2.gallery.example/2/AlbumTwo/clipTwo_720p.mp4"
                              type="video/mp4" res="720">
                    </video>
                    <span class="duration">1:02:03</span>
                """,
            ),
        }
    )
    adapter = GallerySourceAdapter(
        profile=SAMPLE_PROFILES.gallery,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 100)

    assert result.kind == "playlist"
    assert result.metadata["title"] == "Gallery search: sample studio"
    assert [entry["id"] for entry in result.entries] == [
        "AlbumOne-clipOne",
        "AlbumTwo-clipTwo",
    ]
    assert result.entries[0]["title"] == "First & album"
    assert result.entries[0]["uploader"] == "Alice"
    assert result.entries[0]["duration"] == 62
    assert result.entries[0]["download_url"].endswith("clipOne_720p.mp4")
    assert result.entries[0]["webpage_url"] == first_album
    assert result.entries[0]["referer"] == first_album
    assert result.entries[1]["duration"] == 3723
    assert session.requests == [source_url, first_album, second_album]


async def test_gallery_adapter_limits_album_entries() -> None:
    album_url = "https://www.gallery.example/a/AlbumOne"
    session = FakeSession(
        {
            album_url: FakeResponse(
                album_url,
                text="""
                    <h1 class="album-title-page">Album</h1>
                    <a id="user_name" href="/Alice">Alice</a>
                    <video><source src="https://v1.gallery.example/a/AlbumOne/one_720p.mp4"></video>
                    <span class="duration">00:01</span>
                    <video><source src="https://v1.gallery.example/a/AlbumOne/two_720p.mp4"></video>
                    <span class="duration">00:02</span>
                """,
            )
        }
    )

    result = await GallerySourceAdapter(profile=SAMPLE_PROFILES.gallery, session_factory=lambda: session).probe(album_url, 1)

    assert result.kind == "playlist"
    assert len(result.entries) == 1
    assert result.entries[0]["id"] == "AlbumOne-one"


@pytest.mark.parametrize(
    "url",
    [
        "https://groups.example/groups/sample.studio/videos",
        "https://www.groups.example/groups/sample.studio/videos/",
    ],
)
def test_group_adapter_matches_group_video_galleries(url: str) -> None:
    assert GroupSourceAdapter(profile=SAMPLE_PROFILES.group).supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://groups.example/groups/sample.studio",
        "https://groups.example/groups/sample.studio/photos",
        "https://groups.example/posts/12345",
        "https://example.com/groups/sample.studio/videos",
    ],
)
def test_group_adapter_leaves_other_urls_to_ytdlp(url: str) -> None:
    assert not GroupSourceAdapter(profile=SAMPLE_PROFILES.group).supports(url)


def test_group_adapter_normalizes_signed_video_play_url() -> None:
    encoded = base64.b64encode(b"videos/2025/01/sample_clip-01.mp4").decode().rstrip("=")
    signed_url = (
        "https://groups.example/video/play?"
        f"src={encoded}&exp=2000000000&sig=temporary"
    )

    assert GroupSourceAdapter(profile=SAMPLE_PROFILES.group)._media_url(
        "https://groups.example/posts/100001", signed_url
    ) == "https://media.example/uploads/videos/2025/01/sample_clip-01.mp4"


def test_group_adapter_rejects_unsafe_signed_video_path() -> None:
    encoded = base64.b64encode(b"videos/2025/01/../secret.mp4").decode()
    signed_url = f"https://groups.example/video/play?src={encoded}"

    assert (
        GroupSourceAdapter(profile=SAMPLE_PROFILES.group)._media_url(
            "https://groups.example/posts/100001", signed_url
        )
        is None
    )


async def test_group_adapter_expands_authenticated_group_and_paginates() -> None:
    source_url = "https://groups.example/groups/sample.studio/videos"
    post_one = "https://groups.example/posts/101"
    post_two = "https://groups.example/posts/102"
    post_three = "https://groups.example/posts/103"
    load_url = "https://groups.example/includes/ajax/data/load.php"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <div class="profile-avatar-wrapper">
                      <img class="js_show-avatar-buttons"
                           src="https://media.example/uploads/group.webp">
                    </div>
                    <div class="profile-name-wrapper"><a href="/groups/sample.studio">
                      Sample Studio
                    </a></div>
                    <ul>
                      <li><a class="pg_video" href="/posts/101">
                        <div style="background-image:url('https://media.example/uploads/one.jpg')"
                             aria-label="First hint"></div>
                      </a></li>
                      <li><a class="pg_video" href="/posts/102">
                        <img src="https://media.example/uploads/two.jpg" alt="Second hint">
                      </a></li>
                    </ul>
                    <div class="js_see-more" data-get="videos" data-id="105"></div>
                """,
            ),
            post_one: FakeResponse(
                post_one,
                text="""
                    <meta property="og:title" content="Sample Studio - First clip - post №101">
                    <meta property="og:description" content="First description">
                    <a class="js_moment" data-time="2025-01-02 12:00:00"></a>
                    <div class="vid-placeholder"
                         data-src="https://media.example/uploads/videos/first.mp4"
                         data-poster="https://media.example/uploads/first.webp"
                         data-length="62.5"></div>
                """,
            ),
            post_two: FakeResponse(
                post_two,
                text="""
                    <meta property="og:title" content="Sample Studio - Second clip - post #102">
                    <video poster="https://media.example/uploads/second.webp">
                      <source src="https://media.example/uploads/videos/second.mp4"
                              type="video/mp4">
                    </video>
                """,
            ),
            post_three: FakeResponse(
                post_three,
                text="""
                    <meta property="og:title" content="Sample Studio - Third clip - post 103">
                    <div class="post-text-plain">Third description</div>
                    <div class="vid-placeholder"
                         data-src="https://media.example/uploads/videos/third.mp4"></div>
                """,
            ),
        },
        post_responses={
            f"{load_url}?offset=1": FakeResponse(
                load_url,
                json_value={
                    "data": '<li><a class="pg_video" href="/posts/103">Third</a></li>'
                },
            ),
        },
    )
    adapter = GroupSourceAdapter(
        profile=SAMPLE_PROFILES.group,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 3)

    assert result.kind == "channel"
    assert result.metadata["title"] == "Sample Studio videos"
    assert result.metadata["channel_thumbnail"] == "https://media.example/uploads/group.webp"
    assert [entry["id"] for entry in result.entries] == ["101", "102", "103"]
    assert result.entries[0]["title"] == "Sample Studio - First clip"
    assert result.entries[0]["duration"] == 62.5
    assert result.entries[0]["upload_date"] == "20250102"
    assert result.entries[0]["description"] == "First description"
    assert result.entries[0]["download_url"].endswith("first.mp4")
    assert result.entries[0]["referer"] == post_one
    assert result.entries[2]["description"] == "Third description"
    assert session.requests == [
        source_url,
        post_one,
        post_two,
        f"{load_url}?offset=1",
        post_three,
    ]


async def test_group_adapter_reports_login_requirement() -> None:
    source_url = "https://groups.example/groups/sample.studio/videos"
    post_url = "https://groups.example/posts/101"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <div class="profile-name-wrapper"><a>Sample Studio</a></div>
                    <a class="pg_video" href="/posts/101">Video</a>
                    <div class="js_see-more" data-get="videos" data-id="105"></div>
                """,
            ),
            post_url: FakeResponse(
                post_url,
                text='<div class="video-auth-overlay">You must log in to watch</div>',
            ),
        }
    )

    with pytest.raises(SourceAdapterError, match="requires login"):
        await GroupSourceAdapter(profile=SAMPLE_PROFILES.group, session_factory=lambda: session).probe(
            source_url, 100
        )


async def test_group_adapter_retries_with_fallback_login_session(tmp_path: Path) -> None:
    source_url = "https://groups.example/groups/sample.studio/videos"
    post_url = "https://groups.example/posts/101"
    primary_cookie = tmp_path / "primary.txt"
    fallback_cookie = tmp_path / "fallback.txt"
    for path, user in ((primary_cookie, "old-user"), (fallback_cookie, "saved-user")):
        path.write_text(
            "# Netscape HTTP Cookie File\n"
            f".groups.example\tTRUE\t/\tTRUE\t4102444800\tc_user\t{user}\n"
            ".groups.example\tTRUE\t/\tTRUE\t4102444800\txs\tsession\n",
            encoding="utf-8",
        )
    expired_session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text=(
                    '<a class="pg_video" href="/posts/101">Video</a>'
                    '<div class="js_see-more" data-get="videos" data-id="105"></div>'
                ),
            ),
            post_url: FakeResponse(
                post_url,
                text='<div class="video-auth-overlay">You must log in to watch</div>',
            ),
        }
    )
    saved_session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text=(
                    '<div class="profile-name-wrapper"><a>Sample Studio</a></div>'
                    '<a class="pg_video" href="/posts/101">Video</a>'
                    '<div class="js_see-more" data-get="videos" data-id="105"></div>'
                ),
            ),
            post_url: FakeResponse(
                post_url,
                text=(
                    '<meta property="og:title" content="Recovered video">'
                    '<div class="vid-placeholder" '
                    'data-src="https://media.example/uploads/videos/recovered.mp4"></div>'
                ),
            ),
        }
    )
    sessions = iter((expired_session, saved_session))
    adapter = GroupSourceAdapter(
        profile=SAMPLE_PROFILES.group,
        cookie_file=primary_cookie,
        fallback_cookie_files=(fallback_cookie,),
        session_factory=lambda: next(sessions),
        sleeper=lambda _: None,
    )

    result = await adapter.probe(source_url, 1)

    assert result.entries[0]["title"] == "Recovered video"
    assert expired_session.cookies.values[0][1] == "old-user"
    assert saved_session.cookies.values[0][1] == "saved-user"
    assert GroupSourceAdapter(profile=SAMPLE_PROFILES.group).has_login_cookies(fallback_cookie)


async def test_group_adapter_keeps_empty_group_as_refreshable_source() -> None:
    source_url = "https://groups.example/groups/NorthStudio/videos"
    session = FakeSession(
        {
            source_url: FakeResponse(
                source_url,
                text="""
                    <div class="profile-name-wrapper">
                      <a>North Studio / Studio One / studio sample</a>
                    </div>
                    <div class="empty-state">No videos yet</div>
                """,
            ),
        }
    )

    result = await GroupSourceAdapter(
        profile=SAMPLE_PROFILES.group,
        session_factory=lambda: session,
        sleeper=lambda _: None,
    ).probe(source_url, 100)

    assert result.kind == "channel"
    assert result.entries == []
    assert result.metadata["id"] == "northstudio"
    assert result.metadata["title"] == (
        "North Studio / Studio One / studio sample videos"
    )
    assert session.requests == [source_url]


async def test_ytdlp_client_routes_matching_sources_through_adapter(
    tmp_path: Path,
) -> None:
    class FakeAdapter:
        def supports(self, url: str) -> bool:
            return url == "https://www.profiles.example/profiles/alice"

        async def probe(self, url: str, max_entries: int) -> AdaptedSource:
            assert max_entries == 25
            return AdaptedSource(
                url=url,
                kind="channel",
                metadata={"_type": "playlist", "extractor": "profile"},
                entries=[{"id": "abc", "url": "https://www.profiles.example/video.abc/_"}],
            )

    client = YtDlpClient(
        "missing-yt-dlp",
        tmp_path,
        max_probe_entries=25,
        source_adapters=(FakeAdapter(),),
    )

    result = await client.probe("https://www.profiles.example/profiles/alice")

    assert result.kind == "channel"
    assert result.metadata["extractor"] == "profile"
    assert result.entries[0]["id"] == "abc"


async def test_profile_adapter_catalogues_videos_through_the_service(
    config: Config,
    database: Database,
) -> None:
    source_url = "https://www.profiles.example/profiles/alice"
    page_url = f"{source_url}/videos/new/0"
    session = FakeSession(
        {
            source_url: FakeResponse(source_url, text=profile_page()),
            page_url: FakeResponse(
                page_url,
                json_value={
                    "videos": [
                        {
                            "id": "abc123",
                            "eid": "first-upload",
                            "tf": "First upload",
                        }
                    ]
                },
            ),
        }
    )
    service = DwnshelfService(config, database)
    service.ytdlp.source_adapters = (
        ProfileSourceAdapter(profile=SAMPLE_PROFILES.profile, session_factory=lambda: session),
    )
    job_id = database.create_job(
        "discover_url", payload={"url": source_url, "auto_download": False}
    )

    await service._discover(
        job_id,
        {"url": source_url, "auto_download": False},
    )

    sources = database.list_sources()
    videos = database.list_videos(status="discovered")
    assert len(sources) == 1
    assert sources[0]["kind"] == "channel"
    assert sources[0]["creator_name"] == "Alice"
    assert len(videos) == 1
    assert videos[0]["extractor"] == "profile"
    assert videos[0]["media_id"] == "abc123"
    assert videos[0]["title"] == "First upload"
    assert videos[0]["source_url"] == (
        "https://www.profiles.example/video.abc123/first-upload"
    )
