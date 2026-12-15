from __future__ import annotations

import asyncio
import shutil
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from curl_cffi import requests

from dwnshelf.plugins.base import SourceAdapterError
from dwnshelf.plugins.network import load_cookie_file, run_adapter_probe, safe_request
from dwnshelf.service import DwnshelfService


def response(url, status=200, location=None):
    return SimpleNamespace(url=url, status_code=status, headers={"Location": location}, content=b"ok")


def request(session, url="https://example.com/profile", **kwargs):
    return safe_request(
        session, "get", url, allowed_host=lambda host: host == "example.com",
        site_name="Fixture", timeout_seconds=1, **kwargs,
    )


@pytest.mark.parametrize("destination", [
    "http://127.0.0.1/private", "https://attacker.example/private",
    "https://example.com.attacker.invalid/private", "https://user:secret@example.com/private",
    "file:///etc/passwd", "ftp://example.com/private",
])
def test_redirect_rejected_before_requesting_unsafe_target(monkeypatch, destination):
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        assert kwargs["allow_redirects"] is False
        return response(url, 302, destination)

    with pytest.raises(SourceAdapterError, match="unsafe request URL"):
        request(SimpleNamespace(get=get))
    assert calls == ["https://example.com/profile"]


def test_same_site_redirect_is_followed_only_after_validating_each_hop(monkeypatch):
    validated, called = [], []
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", validated.append)

    def get(url, **kwargs):
        assert validated[-1] == url
        called.append(url)
        return response(url, 302, "/canonical") if len(called) == 1 else response(url)

    result = request(SimpleNamespace(get=get))
    assert result.url == "https://example.com/canonical"
    assert validated == called == ["https://example.com/profile", "https://example.com/canonical"]


def test_private_dns_answer_never_reaches_http_client(monkeypatch):
    monkeypatch.setattr("dwnshelf.ytdlp.socket.getaddrinfo", lambda *_args, **_kwargs: [
        (2, 1, 6, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(SourceAdapterError, match="private or local"):
        request(SimpleNamespace())


def test_post_redirect_is_not_replayed_with_credentials(monkeypatch):
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)
    called = []

    def post(url, **kwargs):
        called.append(url)
        return response(url, 307, "/different-handler")

    with pytest.raises(SourceAdapterError, match="unexpected redirect"):
        safe_request(
            SimpleNamespace(post=post), "post", "https://example.com/signin",
            allowed_host=lambda host: host == "example.com", site_name="Fixture",
            timeout_seconds=1, data={"password": "fixture-secret"},
        )
    assert called == ["https://example.com/signin"]


def test_actual_curl_transfer_aborts_at_body_limit(monkeypatch):
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "1000000")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x" * 10000)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with (
            requests.Session(trust_env=False) as session,
            pytest.raises(SourceAdapterError, match="large response"),
        ):
            safe_request(
                session, "get", f"http://127.0.0.1:{server.server_port}/",
                allowed_host=lambda host: host == "127.0.0.1", site_name="Fixture",
                timeout_seconds=2, max_response_bytes=1024,
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_cookie_import_preserves_secure_attributes_and_skips_expired(tmp_path):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text(
        "# Netscape HTTP Cookie File\n"
        f".example.com\tTRUE\t/private\tTRUE\t{int(time.time()) + 3600}\txs\tsecret\n"
        ".example.com\tTRUE\t/\tFALSE\t1\texpired\tobsolete\n"
    )
    with requests.Session() as session:
        load_cookie_file(session, cookies)
        values = list(session.cookies.jar)
    assert len(values) == 1
    assert values[0].secure is True
    assert values[0].path == "/private"
    assert values[0].expires is not None


def test_cookie_staging_is_private_even_during_replacement(config, tmp_path, monkeypatch):
    source = tmp_path / "cookies.txt"
    original = shutil.copyfile
    observed = []

    def inspect_copy(path, temporary):
        observed.append(temporary.stat().st_mode & 0o777)
        return original(path, temporary)

    monkeypatch.setattr(shutil, "copyfile", inspect_copy)
    for value in ("initial fixture", "updated fixture"):
        source.write_text(value)
        output = DwnshelfService._stage_cookie_file(replace(config, cookie_file=source))
        assert output.read_text() == value
        assert output.stat().st_mode & 0o777 == 0o600
    assert observed == [0o600, 0o600]


async def test_adapter_cancellation_joins_current_request_and_stops_pagination(monkeypatch):
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)
    started, release = threading.Event(), threading.Event()
    called = []

    def get(url, **kwargs):
        called.append(url)
        started.set()
        assert release.wait(2)
        return response(url)

    def probe():
        for _ in range(10):
            request(SimpleNamespace(get=get))

    task = asyncio.create_task(run_adapter_probe(probe))
    assert await asyncio.to_thread(started.wait, 1)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert called == ["https://example.com/profile"]


async def test_adapter_total_deadline_stops_repeated_successful_pages(monkeypatch):
    monkeypatch.setattr("dwnshelf.plugins.network._validate_public_address", lambda _url: None)
    stopped = threading.Event()

    def get(url, **kwargs):
        time.sleep(0.002)
        return response(url)

    def probe():
        try:
            while True:
                request(SimpleNamespace(get=get))
        finally:
            stopped.set()

    with pytest.raises(SourceAdapterError, match="time limit"):
        await asyncio.wait_for(run_adapter_probe(probe, timeout_seconds=0.02), 1)
    assert stopped.is_set()
