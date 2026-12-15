"""Bounded HTTP requests for bundled source adapters."""

from __future__ import annotations

import asyncio
import contextvars
import http.cookiejar
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from curl_cffi.curl import CURL_WRITEFUNC_ERROR

from ..background import join_cancelled_thread
from .base import SourceAdapterError

_probe_cancelled: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "adapter_probe_cancelled", default=None
)


async def run_adapter_probe(function, /, *args, timeout_seconds: float = 300):
    cancelled = threading.Event()
    token = _probe_cancelled.set(cancelled)
    try:
        task = asyncio.create_task(asyncio.to_thread(function, *args))
    finally:
        _probe_cancelled.reset(token)
    try:
        # Python 3.11 wait_for adds an intermediate waiter. A direct timeout
        # lets a caller's cancel signal the probe before its next request.
        async with asyncio.timeout(timeout_seconds):
            return await asyncio.shield(task)
    except (asyncio.CancelledError, TimeoutError) as exc:
        cancelled.set()
        await join_cancelled_thread(task)
        if isinstance(exc, TimeoutError):
            raise SourceAdapterError("Source inspection exceeded its time limit") from exc
        raise


def _validate_public_address(url: str) -> None:
    # Import lazily: yt-dlp imports the plugin registry while it is initialized.
    from ..ytdlp import validate_resolved_public_url

    validate_resolved_public_url(url)


def load_cookie_file(session: Any, path: Path | None) -> None:
    if not path or not path.is_file():
        return
    jar = http.cookiejar.MozillaCookieJar(str(path))
    try:
        jar.load(ignore_discard=True, ignore_expires=False)
    except (OSError, http.cookiejar.LoadError) as exc:
        raise SourceAdapterError(
            "The configured cookie file is not valid Netscape format"
        ) from exc
    # Reconstructing cookies from name/value drops Secure and expiry attributes.
    session.cookies.update(jar)


def safe_request(
    session: Any,
    method: str,
    url: str,
    *,
    allowed_host: Callable[[str | None], bool],
    site_name: str,
    timeout_seconds: float,
    max_response_bytes: int = 5_000_000,
    **kwargs: Any,
) -> Any:
    for _ in range(6):
        cancelled = _probe_cancelled.get()
        if cancelled is not None and cancelled.is_set():
            raise SourceAdapterError("Source inspection was cancelled")
        parsed = urlparse(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not allowed_host(parsed.hostname)
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise SourceAdapterError(f"{site_name} returned an unsafe request URL")
        try:
            _validate_public_address(url)
        except ValueError as exc:
            raise SourceAdapterError(str(exc)) from exc
        content = bytearray()
        oversized = False

        def receive(chunk: bytes, *, content=content, cancelled=cancelled) -> int:
            nonlocal oversized
            if cancelled is not None and cancelled.is_set():
                return CURL_WRITEFUNC_ERROR
            if len(content) + len(chunk) > max_response_bytes:
                oversized = True
                return CURL_WRITEFUNC_ERROR
            content.extend(chunk)
            return len(chunk)

        try:
            response = getattr(session, method)(
                url,
                impersonate="chrome",
                timeout=timeout_seconds,
                allow_redirects=False,
                content_callback=receive,
                **kwargs,
            )
        except Exception as exc:
            if oversized:
                raise SourceAdapterError(
                    f"{site_name} returned an unexpectedly large response"
                ) from exc
            raise SourceAdapterError(f"Unable to reach {site_name}: {exc}") from exc
        if oversized or len(getattr(response, "content", b"")) > max_response_bytes:
            raise SourceAdapterError(f"{site_name} returned an unexpectedly large response")
        if cancelled is not None and cancelled.is_set():
            raise SourceAdapterError("Source inspection was cancelled")
        if content:
            response.content = bytes(content)
        status = int(getattr(response, "status_code", 0))
        if 300 <= status < 400:
            location = getattr(response, "headers", {}).get("Location")
            if method != "get" or not location:
                raise SourceAdapterError(f"{site_name} returned an unexpected redirect")
            # Validate the next address before making the next request. Checking
            # response.url after automatic redirects is too late to protect it.
            url = urljoin(url, location)
            continue
        return response
    raise SourceAdapterError(f"{site_name} returned too many redirects")
