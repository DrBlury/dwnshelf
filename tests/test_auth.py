from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from httpx2 import MockTransport, RequestError, Response

from dwnshelf.auth import _authorized_user, _safe_return_path
from dwnshelf.config import Config
from dwnshelf.main import create_app


def oidc_config(config: Config, **changes) -> Config:
    values = {
        "oidc_issuer_url": "https://identity.example.com",
        "oidc_client_id": "dwnshelf-web",
        "oidc_client_secret": "client-secret",
        "oidc_redirect_uri": "https://media.example.com/auth/callback",
        "oidc_provider_name": "Example ID",
        "oidc_allowed_emails": frozenset({"owner@example.com"}),
        "auth_session_secret": "s" * 48,
        "auth_cookie_secure": False,
    }
    values.update(changes)
    return replace(config, **values)


class FakeOidcClient:
    def __init__(self, claims: dict[str, object]):
        self.claims = claims

    async def authorize_redirect(self, _request, redirect_uri: str):
        return RedirectResponse(
            f"https://identity.example.com/authorize?redirect_uri={redirect_uri}",
            status_code=302,
        )

    async def authorize_access_token(self, _request):
        return {"userinfo": self.claims, "id_token": "not-persisted", "access_token": "not-persisted"}


class UnavailableOidcClient:
    async def authorize_redirect(self, _request, _redirect_uri: str):
        raise RequestError("identity service unavailable")


@pytest.mark.parametrize(
    "token_case",
    ["valid", "wrong_nonce", "wrong_issuer", "expired", "bad_signature", "missing_id_token"],
)
def test_real_oidc_exchange_validates_tokens_and_pkce(config: Config, token_case: str) -> None:
    settings = oidc_config(config)
    app = create_app(settings)
    secret = b"test-signing-key-longer-than-thirty-two-bytes"
    authorization: dict[str, list[str]] = {}
    requests_seen: list[str] = []

    def base64url(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).decode().rstrip("=")

    def handle(request):
        path = request.url.path
        requests_seen.append(path)
        if path == "/.well-known/openid-configuration":
            return Response(200, json={
                "issuer": settings.oidc_issuer_url,
                "authorization_endpoint": "https://identity.example.com/authorize",
                "token_endpoint": "https://identity.example.com/token",
                "jwks_uri": "https://identity.example.com/jwks",
                "id_token_signing_alg_values_supported": ["HS256"],
            })
        if path == "/jwks":
            return Response(200, json={"keys": [{"kty": "oct", "kid": "test", "k": base64url(secret)}]})
        assert path == "/token", f"Unexpected identity-provider request: {path}"
        parameters = parse_qs(request.content.decode())
        assert parameters["code"] == ["test-code"]
        verifier = parameters["code_verifier"][0]
        assert base64url(hashlib.sha256(verifier.encode()).digest()) == authorization["code_challenge"][0]
        claims = {
            "iss": settings.oidc_issuer_url,
            "aud": settings.oidc_client_id,
            "sub": "real-oidc-user",
            "email": "owner@example.com",
            "email_verified": True,
            "iat": int(time.time()),
            "exp": int(time.time()) + 600,
            "nonce": authorization["nonce"][0],
        }
        if token_case == "wrong_nonce":
            claims["nonce"] = "wrong-nonce"
        elif token_case == "wrong_issuer":
            claims["iss"] = "https://other-issuer.example.com"
        elif token_case == "expired":
            claims["exp"] = int(time.time()) - 600
        header = base64url(json.dumps({"alg": "HS256", "kid": "test"}).encode())
        payload = base64url(json.dumps(claims).encode())
        signing_input = f"{header}.{payload}".encode()
        signing_secret = secret if token_case != "bad_signature" else b"different-secret"
        signature = base64url(hmac.new(signing_secret, signing_input, hashlib.sha256).digest())
        token = {"access_token": "not-stored", "token_type": "Bearer", "expires_in": 600}
        if token_case != "missing_id_token":
            token["id_token"] = f"{header}.{payload}.{signature}"
        return Response(200, json=token)

    app.state.oidc_client.client_kwargs["transport"] = MockTransport(handle)
    with TestClient(app, follow_redirects=False) as client:
        login = client.get("/auth/login?next=/library")
        assert login.status_code == 302
        authorization.update(parse_qs(urlsplit(login.headers["location"]).query))
        assert authorization["code_challenge_method"] == ["S256"]
        callback = client.get("/auth/callback?" + urlencode({
            "code": "test-code", "state": authorization["state"][0],
        }))
        assert callback.status_code == 303
        state = client.get("/api/auth").json()
        if token_case == "valid":
            assert callback.headers["location"] == "/library"
            assert state["user"]["sub"] == "real-oidc-user"
        else:
            assert callback.headers["location"] == "/login?error=oauth"
            assert state["authenticated"] is False
        assert "/token" in requests_seen


def test_oidc_gate_login_callback_and_logout(config: Config) -> None:
    app = create_app(oidc_config(config))
    creator_id = app.state.database.upsert_creator(name="Private Creator")
    media = config.library_dir / "private.mp4"
    thumbnail = config.library_dir / "private.jpg"
    media.write_bytes(b"media")
    thumbnail.write_bytes(b"thumbnail")
    video_id, _ = app.state.database.upsert_video(
        extractor="generic",
        media_id="private-video",
        source_url="https://example.com/private-video",
        title="Private video",
        creator_id=creator_id,
        creator_name="Private Creator",
        file_path=str(media),
        thumbnail_path=str(thumbnail),
        status="available",
    )
    app.state.oidc_client = FakeOidcClient(
        {
            "sub": "user-123",
            "name": "Library Owner",
            "email": "owner@example.com",
            "email_verified": True,
            "picture": "https://images.example.com/owner.jpg",
        }
    )

    with TestClient(app, follow_redirects=False) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.headers["x-frame-options"] == "DENY"
        assert "script-src 'self'" in health.headers["content-security-policy"]

        protected_api = client.get("/api/stats")
        assert protected_api.status_code == 401
        assert protected_api.json() == {"detail": "Authentication required"}

        page = client.get("/")
        assert page.status_code == 303
        assert page.headers["location"] == "/login?next=%2F"

        login_page = client.get("/login?next=/%23settings")
        assert login_page.status_code == 200
        assert "Example ID" in login_page.text
        assert "Private by design" in login_page.text
        assert login_page.headers["cache-control"] == "no-store"

        start = client.get("/auth/login?next=/%23settings")
        assert start.status_code == 302
        assert start.headers["location"].startswith(
            "https://identity.example.com/authorize"
        )

        callback = client.get("/auth/callback")
        assert callback.status_code == 303
        assert callback.headers["location"] == "/#settings"
        assert "access_token" not in client.cookies.get("dwnshelf_session", "")

        state = client.get("/api/auth")
        assert state.status_code == 200
        assert state.json()["user"] == {
            "sub": "user-123",
            "name": "Library Owner",
            "email": "owner@example.com",
            "picture": "https://images.example.com/owner.jpg",
        }
        assert client.get("/api/stats").status_code == 200

        protected_thumbnail = client.get(f"/api/videos/{video_id}/thumbnail")
        assert protected_thumbnail.status_code == 200
        assert protected_thumbnail.headers["cache-control"] == (
            "private, max-age=0, must-revalidate"
        )

        cross_site = client.post(
            "/api/library/scan",
            headers={"origin": "https://evil.example", "sec-fetch-site": "cross-site"},
        )
        assert cross_site.status_code == 403
        same_origin = client.post(
            "/api/library/scan",
            headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"},
        )
        assert same_origin.status_code == 202

        logout = client.post("/auth/logout")
        assert logout.status_code == 303
        assert logout.headers["location"] == "/login?signed-out=1"
        assert client.get("/api/stats").status_code == 401


def test_oidc_rejects_accounts_outside_the_allowlist(config: Config) -> None:
    app = create_app(oidc_config(config))
    app.state.oidc_client = FakeOidcClient(
        {
            "sub": "user-456",
            "email": "visitor@example.net",
            "email_verified": True,
        }
    )
    with TestClient(app, follow_redirects=False) as client:
        client.get("/auth/login")
        callback = client.get("/auth/callback")
        assert callback.status_code == 303
        assert callback.headers["location"] == "/login?error=not-allowed"
        assert client.get("/api/stats").status_code == 401


def test_google_domain_access_requires_the_workspace_claim(config: Config) -> None:
    google = oidc_config(
        config,
        oidc_issuer_url="https://accounts.google.com",
        oidc_allowed_emails=frozenset(),
        oidc_allowed_domains=frozenset({"example.com"}),
    )
    with pytest.raises(PermissionError):
        _authorized_user(
            google,
            {
                "sub": "google-user",
                "email": "owner@example.com",
                "email_verified": True,
            },
        )
    user = _authorized_user(
        google,
        {
            "sub": "google-user",
            "email": "owner@example.com",
            "email_verified": True,
            "hd": "example.com",
        },
    )
    assert user["sub"] == "google-user"


def test_google_exact_email_allowlist_takes_precedence_over_domain_rule(config: Config) -> None:
    google = oidc_config(
        config,
        oidc_issuer_url="https://accounts.google.com",
        oidc_allowed_domains=frozenset({"example.com"}),
    )
    assert _authorized_user(
        google,
        {"sub": "personal-google", "email": "owner@example.com", "email_verified": True},
    )["sub"] == "personal-google"


def test_local_mode_rejects_cross_site_mutations_without_side_effects(config: Config) -> None:
    app = create_app(config)
    with TestClient(app) as client:
        for headers in (
            {"origin": "https://evil.example"},
            {"sec-fetch-site": "cross-site"},
            {"origin": "http://[malformed"},
            {"origin": "http://testserver/invalid-origin-path"},
            {"origin": "null"},
        ):
            response = client.post("/api/library/scan", headers=headers)
            assert response.status_code == 403
        assert app.state.database.list_jobs() == []
        assert client.post(
            "/api/library/scan", headers={"origin": "http://testserver:80"}
        ).status_code == 202
        assert client.post("/api/library/scan").status_code == 202


def _signed_in_cookie(app) -> str:
    app.state.oidc_client = FakeOidcClient(
        {"sub": "owner", "email": "owner@example.com", "email_verified": True}
    )
    with TestClient(app, follow_redirects=False) as client:
        client.get("/auth/login")
        assert client.get("/auth/callback").status_code == 303
        assert client.get("/api/stats").status_code == 200
        return client.cookies["dwnshelf_session"]


@pytest.mark.parametrize(
    "changes",
    [
        {"oidc_allowed_emails": frozenset({"new-owner@example.com"})},
        {"oidc_issuer_url": "https://other-identity.example.com"},
        {"oidc_client_id": "different-client"},
    ],
)
def test_oidc_policy_changes_invalidate_existing_sessions(config: Config, changes) -> None:
    original = oidc_config(config)
    cookie = _signed_in_cookie(create_app(original))
    app = create_app(replace(original, **changes))
    with TestClient(app) as client:
        client.cookies.set("dwnshelf_session", cookie)
        assert client.get("/api/stats").status_code == 401
        assert client.get("/api/auth").json()["authenticated"] is False


def test_oidc_session_lifetime_cannot_be_extended_by_activity(config: Config, monkeypatch) -> None:
    from dwnshelf import auth

    current_time = 1_000_000.0
    monkeypatch.setattr(auth, "time", lambda: current_time)
    app = create_app(oidc_config(config, auth_session_max_age=300))
    cookie = _signed_in_cookie(app)
    with TestClient(app) as client:
        client.cookies.set("dwnshelf_session", cookie)
        current_time += 299
        assert client.get("/api/stats").status_code == 200
        current_time += 2
        assert client.get("/api/stats").status_code == 401
        assert client.get("/api/auth").json()["authenticated"] is False


def test_oidc_configuration_is_fail_closed(config: Config) -> None:
    with pytest.raises(ValueError, match="allowlist"):
        oidc_config(config, oidc_allowed_emails=frozenset()).validate()
    with pytest.raises(ValueError, match="32 characters"):
        oidc_config(config, auth_session_secret="short").validate()
    with pytest.raises(ValueError, match="HTTPS"):
        oidc_config(config, oidc_issuer_url="http://identity.example.com").validate()
    with pytest.raises(ValueError, match="query or fragment"):
        oidc_config(
            config, oidc_issuer_url="https://identity.example.com?tenant=unsafe"
        ).validate()


def test_invalid_security_boolean_fails_closed(monkeypatch) -> None:
    monkeypatch.setenv("DWNSHELF_AUTH_COOKIE_SECURE", "treu")
    with pytest.raises(ValueError, match="DWNSHELF_AUTH_COOKIE_SECURE must be a boolean"):
        Config.from_env()


@pytest.mark.parametrize(
    "url",
    ["https://identity.example.com:invalid", "https://[broken", "https://", "https://identity.example.com\n"],
)
def test_invalid_oidc_urls_are_rejected(config: Config, url: str) -> None:
    with pytest.raises(ValueError, match="DWNSHELF_OIDC_ISSUER_URL"):
        oidc_config(config, oidc_issuer_url=url).validate()


def test_site_identity_is_escaped_and_exposed_as_data(config: Config) -> None:
    custom = replace(
        config,
        site_name="Northstar <Library>",
        site_tagline="Keep what matters.",
        site_description="A hosted archive.",
        site_logo_url="https://assets.example.com/mark.svg",
        site_accent="#2F7D6D",
        site_theme="daylight",
    )
    with TestClient(create_app(custom)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Northstar &lt;Library&gt;" in page.text
        assert '"accent":"#2F7D6D"' in page.text
        assert '"default_theme":"daylight"' in page.text
        assert "<Library>" not in page.text
        assert client.get("/api/auth").json() == {
            "enabled": False,
            "authenticated": True,
            "provider": None,
            "user": None,
        }


def test_oidc_discovery_failure_returns_to_the_login_page(config: Config) -> None:
    app = create_app(oidc_config(config))
    app.state.oidc_client = UnavailableOidcClient()
    with TestClient(app, follow_redirects=False) as client:
        response = client.get("/auth/login")
        assert response.status_code == 303
        assert response.headers["location"] == "/login?error=oauth"
        assert client.get("/api/stats").status_code == 401


def test_trusted_host_rejections_keep_security_headers(config: Config) -> None:
    app = create_app(replace(config, trusted_hosts=("media.example.com",)))
    with TestClient(app) as client:
        rejected = client.get("/api/health", headers={"host": "unexpected.example"})
        assert rejected.status_code == 400
        assert rejected.headers["x-frame-options"] == "DENY"
        accepted = client.get("/api/health", headers={"host": "media.example.com"})
        assert accepted.status_code == 200


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/#settings", "/#settings"),
        ("/library?page=2", "/library?page=2"),
        ("https://evil.example/", "/"),
        ("//evil.example/", "/"),
        ("javascript:alert(1)", "/"),
        ("http://[invalid", "/"),
        ("/\\evil.example/", "/"),
        ("/path\n", "/"),
    ],
)
def test_auth_return_paths_cannot_leave_the_site(value: str, expected: str) -> None:
    assert _safe_return_path(value) == expected


def test_playback_is_scoped_to_the_signed_in_subject(config: Config) -> None:
    app = create_app(oidc_config(config))
    media = config.library_dir / "one.mp4"
    media.write_bytes(b"fixture")
    video_id, _ = app.state.database.upsert_video(
        extractor="demo", media_id="one", title="One", creator_id=None, creator_name=None,
        source_url=None, status="available", file_path=str(media),
    )
    with TestClient(app, follow_redirects=False) as client:
        path = f"/api/videos/{video_id}"
        assert client.put(f"{path}/playback", json={"watched": True}).status_code == 401
        for index, subject in enumerate(("first", "second", "first")):
            app.state.oidc_client = FakeOidcClient(
                {"sub": subject, "email": "owner@example.com", "email_verified": True}
            )
            client.get("/auth/login")
            client.get("/auth/callback")
            tracks = client.get(f"{path}/tracks?include_audio=true").json()
            if index == 0:
                scope = tracks["scope"]
                style = {"x": 20, "y": 45, "color": "#ffcc66", "background": False, "pinyin": True}
                settings = {
                    "shown": True, "audio": "2", "audio_offsets": {"2": -180},
                    "primary": "embedded-3", "secondary": "embedded-4",
                    "offsets": {"embedded-3": 120, "embedded-4": -20},
                    "primary_style": style, "secondary_style": {**style, "y": 80},
                }
                url = f"{path}/track-preferences"
                assert client.put(url, json={"scope": scope, **settings}).is_success
                assert client.put(url, json={
                    "scope": scope, **settings, "offsets": {"embedded-3": 61000},
                }).status_code == 422
                assert client.put(url, json={
                    "scope": scope, **settings, "primary_style": {**style, "color": "invalid"},
                }).status_code == 422
                assert client.put(f"{path}/playback", json={"watched": True}).is_success
                assert client.put("/api/watch-later", json={
                    "video_ids": [video_id], "saved": True,
                }).is_success
                bookmark = client.put(f"{path}/bookmarks", json={
                    "position_ms": 2000, "label": "Personal note",
                }).json()["id"]
                assert client.put("/api/home/layout", json={"featured": False}).is_success
                shelf = client.post("/api/shelves", json={
                    "name": "Mine", "filters": {"later": True}, "pinned": True,
                }).json()["id"]
            if subject == "second":
                assert scope != tracks["scope"]
                assert tracks["preferences"] is None
                assert client.put(url, json={"scope": scope, **settings}).status_code == 409
                assert client.delete(f"/api/bookmarks/{bookmark}").status_code == 404
                assert client.delete(f"/api/shelves/{shelf}").status_code == 404
                assert client.put(f"/api/shelves/{shelf}", json={
                    "name": "Edit", "filters": {}
                }).status_code == 404
            home = client.get("/api/home").json()
            if index == 2:
                assert tracks["scope"] == scope and tracks["preferences"] == settings
            assert home["layout"]["featured"] == (subject == "second")
            assert bool(home["pinned"]) == (subject == "first")
            assert bool(home["later"]) == (subject == "first")
            assert bool(client.get(path).json()["saved_at"]) == (subject == "first")
            assert bool(client.get(f"{path}/details").json()["bookmarks"]) == (subject == "first")
            assert client.get("/api/bookmarks").json()["total"] == int(subject == "first")
            assert bool(client.get("/api/search?q=personal").json()["bookmarks"]) == (subject == "first")
            assert bool(client.get("/api/search?q=Mine").json()["shelves"]) == (subject == "first")
            assert len(client.get("/api/shelves?home=true").json()) == int(subject == "first")
            assert bool(client.get(path).json()["watched"]) == (subject == "first")
            assert client.get("/api/videos?watch_state=watched&paginated=true").json()["total"] == int(subject == "first")
            client.post("/auth/logout")
