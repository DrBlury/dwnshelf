from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from html import escape
from time import time
from typing import Any
from urllib.parse import quote, urlsplit

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from httpx2 import HTTPError
from joserfc.errors import JoseError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Config

_PUBLIC_PATHS = {
    "/api/auth",
    "/api/health",
    "/auth/callback",
    "/auth/login",
    "/auth/logout",
    "/login",
}
_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _safe_return_path(value: str | None) -> str:
    if not value or "\\" in value or any(ord(character) < 32 for character in value):
        return "/"
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "/"
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
        return "/"
    if parsed.path.startswith("//"):
        return "/"
    result = parsed.path
    if parsed.query:
        result += f"?{parsed.query}"
    if parsed.fragment:
        result += f"#{parsed.fragment}"
    return result


def _safe_picture(value: object) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not any(ord(character) < 32 for character in value)
    ):
        return value
    return None


def _authorized_user(config: Config, claims: Mapping[str, Any]) -> dict[str, str | None]:
    subject = str(claims.get("sub") or "").strip()
    if not subject or len(subject) > 255:
        raise ValueError("The identity provider did not return a subject identifier")

    email = str(claims.get("email") or "").strip().casefold()
    verified = claims.get("email_verified") is True
    domain = email.rsplit("@", 1)[1] if "@" in email else ""
    exact_match = bool(email and email in config.oidc_allowed_emails)
    domain_match = bool(domain and domain in config.oidc_allowed_domains)
    if not config.oidc_allow_all_users:
        if not verified or not (exact_match or domain_match):
            raise PermissionError("This account is not allowed to access the site")
        if (
            domain_match and not exact_match
            and config.oidc_issuer_url == "https://accounts.google.com"
            and str(claims.get("hd") or "").casefold() != domain
        ):
            raise PermissionError("The hosted domain for this account is not allowed")

    name = str(claims.get("name") or "").strip() or email or "Signed-in user"
    return {
        "sub": subject,
        "name": name[:120],
        "email": email[:254] or None,
        "picture": _safe_picture(claims.get("picture")),
    }


def _session_policy(config: Config) -> str:
    """Invalidate signed identities when their admission policy changes."""
    values = {
        "issuer": config.oidc_issuer_url,
        "client_id": config.oidc_client_id,
        "allowed_emails": sorted(config.oidc_allowed_emails),
        "allowed_domains": sorted(config.oidc_allowed_domains),
        "allow_all_users": config.oidc_allow_all_users,
        "max_age": config.auth_session_max_age,
    }
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; object-src 'none'; "
            "frame-ancestors 'none'; form-action 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "font-src 'self'; img-src 'self' data: https:; media-src 'self' blob:",
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class RequestSafetyMiddleware:
    """Bound request bodies and reject browser cross-site state changes."""

    def __init__(
        self,
        app: Any,
        *,
        max_body_bytes: int,
        enforce_same_origin: bool,
    ) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.enforce_same_origin = enforce_same_origin

    @staticmethod
    def _headers(scope: dict[str, Any]) -> dict[bytes, bytes]:
        return {key.lower(): value for key, value in scope.get("headers", [])}

    @staticmethod
    def _same_origin(origin: str, scope: dict[str, Any], headers: dict[bytes, bytes]) -> bool:
        try:
            parsed = urlsplit(origin)
            host = urlsplit("//" + headers.get(b"host", b"").decode("latin-1"))
            origin_port = parsed.port or (443 if parsed.scheme == "https" else 80)
            scheme = str(scope.get("scheme") or "http")
            host_port = host.port or (443 if scheme == "https" else 80)
        except ValueError:
            return False
        return (
            parsed.scheme in {"http", "https"}
            and parsed.scheme == scheme
            and parsed.hostname is not None
            and parsed.hostname == host.hostname
            and origin_port == host_port
            and not (parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment)
        )

    @staticmethod
    async def _reject(scope: dict[str, Any], receive: Any, send: Any, status: int, detail: str) -> None:
        response = JSONResponse(
            {"detail": detail},
            status_code=status,
            headers={"Cache-Control": "no-store"},
        )
        await response(scope, receive, send)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = self._headers(scope)
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                await self._reject(scope, receive, send, 400, "Invalid Content-Length header")
                return
            if declared_length < 0:
                await self._reject(scope, receive, send, 400, "Invalid Content-Length header")
                return
            if declared_length > self.max_body_bytes:
                await self._reject(scope, receive, send, 413, "Request body is too large")
                return

        method = str(scope.get("method") or "GET").upper()
        if self.enforce_same_origin and method in _STATE_CHANGING_METHODS:
            fetch_site = headers.get(b"sec-fetch-site", b"").decode("latin-1").casefold()
            origin = headers.get(b"origin", b"").decode("latin-1")
            if fetch_site == "cross-site" or (origin and not self._same_origin(origin, scope, headers)):
                await self._reject(scope, receive, send, 403, "Cross-site request rejected")
                return

        # Buffer only up to the configured JSON/import boundary, then replay the
        # original ASGI messages. This catches chunked bodies before Starlette can
        # translate an exception from receive() into a generic parse error.
        received = 0
        messages: list[dict[str, Any]] = []
        while True:
            message = await receive()
            messages.append(message)
            if message.get("type") != "http.request":
                break
            received += len(message.get("body", b""))
            if received > self.max_body_bytes:
                await self._reject(scope, receive, send, 413, "Request body is too large")
                return
            if not message.get("more_body", False):
                break

        index = 0

        async def replay_receive() -> dict[str, Any]:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return await receive()

        await self.app(scope, replay_receive, send)


class AuthenticationGateMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, *, config: Config) -> None:
        super().__init__(app)
        self.session_policy = _session_policy(config)

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.session.get("user"):
            expires_at = request.session.get("auth_expires_at")
            if (
                request.session.get("auth_policy") != self.session_policy
                or not isinstance(expires_at, (int, float))
                or not time() < expires_at
            ):
                request.session.clear()
        path = request.url.path
        if (
            path in _PUBLIC_PATHS
            or path.startswith("/static/")
            or request.session.get("user")
        ):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse(
                {"detail": "Authentication required"},
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )
        return_path = path
        if request.url.query:
            return_path += f"?{request.url.query}"
        return RedirectResponse(
            f"/login?next={quote(return_path, safe='')}", status_code=303
        )


def install_authentication(
    app: FastAPI,
    config: Config,
    *,
    login_html: str,
) -> None:
    """Install optional OIDC login and always-on browser security headers."""

    @app.get("/api/auth")
    async def auth_state(request: Request) -> dict[str, object]:
        return {
            "enabled": config.auth_enabled,
            "authenticated": bool(request.session.get("user"))
            if config.auth_enabled
            else True,
            "provider": config.oidc_provider_name if config.auth_enabled else None,
            "user": request.session.get("user") if config.auth_enabled else None,
        }

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request) -> Response:
        if not config.auth_enabled:
            return RedirectResponse("/", status_code=303)
        if request.session.get("user"):
            return RedirectResponse(
                _safe_return_path(request.query_params.get("next")), status_code=303
            )
        return HTMLResponse(
            login_html,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    # Insert request safety before the optional session/gate middleware. Because
    # Starlette wraps later middleware around earlier middleware, unauthenticated
    # API requests are rejected by the gate without first buffering their body.
    app.add_middleware(
        RequestSafetyMiddleware,
        max_body_bytes=config.max_request_body_bytes,
        enforce_same_origin=True,
    )

    if config.auth_enabled:
        oauth = OAuth()
        remote = oauth.register(
            name="oidc",
            client_id=config.oidc_client_id,
            client_secret=config.oidc_client_secret,
            server_metadata_url=config.oidc_metadata_url,
            client_kwargs={
                "scope": " ".join(config.oidc_scopes),
                "code_challenge_method": "S256",
            },
        )
        if remote is None:
            raise RuntimeError("OIDC client registration failed")
        app.state.oidc_client = remote

        @app.get("/auth/login")
        async def auth_login(request: Request) -> Response:
            request.session["auth_return_to"] = _safe_return_path(
                request.query_params.get("next")
            )
            redirect_uri = config.oidc_redirect_uri or str(
                request.url_for("auth_callback")
            )
            try:
                return await request.app.state.oidc_client.authorize_redirect(
                    request, redirect_uri
                )
            except (OAuthError, HTTPError, RuntimeError, ValueError, TypeError):
                request.session.clear()
                return RedirectResponse("/login?error=oauth", status_code=303)

        @app.get("/auth/callback", name="auth_callback")
        async def auth_callback(request: Request) -> Response:
            try:
                token = await request.app.state.oidc_client.authorize_access_token(
                    request
                )
                # Authlib populates userinfo after validating the OIDC ID token,
                # including its signature, issuer, audience, expiry and nonce.
                # An OAuth access token alone is not proof of an OIDC login.
                if not isinstance(token, Mapping) or not token.get("id_token"):
                    raise ValueError("The identity provider did not return an ID token")
                claims = token.get("userinfo")
                if not isinstance(claims, Mapping):
                    raise TypeError("The identity provider did not return validated claims")
                user = _authorized_user(config, claims)
            except PermissionError:
                request.session.clear()
                return RedirectResponse("/login?error=not-allowed", status_code=303)
            except (OAuthError, HTTPError, JoseError, RuntimeError, ValueError, TypeError):
                request.session.clear()
                return RedirectResponse("/login?error=oauth", status_code=303)

            return_to = _safe_return_path(request.session.pop("auth_return_to", "/"))
            request.session.clear()
            request.session["user"] = user
            request.session["auth_policy"] = _session_policy(config)
            request.session["auth_expires_at"] = time() + config.auth_session_max_age
            return RedirectResponse(return_to, status_code=303)

        @app.post("/auth/logout")
        async def auth_logout(request: Request) -> Response:
            request.session.clear()
            return RedirectResponse("/login?signed-out=1", status_code=303)

        # Starlette inserts new middleware at the outside. Add the gate first so
        # SessionMiddleware populates request.session before the gate runs.
        app.add_middleware(AuthenticationGateMiddleware, config=config)
        app.add_middleware(
            SessionMiddleware,
            secret_key=config.auth_session_secret,
            session_cookie="dwnshelf_session",
            max_age=config.auth_session_max_age,
            same_site="lax",
            https_only=config.auth_cookie_secure,
        )

    if config.trusted_hosts != ("*",):
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=list(config.trusted_hosts),
            www_redirect=False,
        )
    # Add this last so even host-validation and authentication errors receive
    # the browser hardening headers.
    app.add_middleware(SecurityHeadersMiddleware)


def render_login_html(template: str, config: Config, asset_version: str) -> str:
    """Inject safe human-readable labels; structured site data is injected in main."""

    return (
        template.replace("{{SITE_NAME}}", escape(config.site_name))
        .replace("{{SITE_TAGLINE}}", escape(config.site_tagline))
        .replace("{{SITE_DESCRIPTION}}", escape(config.site_description))
        .replace("{{PROVIDER_NAME}}", escape(config.oidc_provider_name))
        .replace("{{ASSET_VERSION}}", asset_version)
    )
