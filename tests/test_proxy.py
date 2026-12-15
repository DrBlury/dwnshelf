from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from dwnshelf.main import create_app


@pytest.mark.parametrize("client_ip,expected", [("192.0.2.2", 200), ("192.0.2.3", 403)])
def test_https_origin_requires_a_trusted_proxy(config, client_ip, expected):
    app = ProxyHeadersMiddleware(create_app(config), trusted_hosts="192.0.2.2")
    with TestClient(app, base_url="http://media.example.com", client=(client_ip, 1234)) as client:
        response = client.put(
            "/api/settings",
            headers={"Origin": "https://media.example.com", "X-Forwarded-Proto": "https"},
            json={"download_format": "best", "write_subtitles": True, "sync_interval_hours": 6},
        )
    assert response.status_code == expected
