"""Rate limits key on an IP the caller cannot choose.

Requests reach the API two ways on Render, and both pass Cloudflare first:
- Directly: Cloudflare sets CF-Connecting-IP to the caller's address.
  X-Forwarded-For keeps whatever the caller sent on its left, so it proves nothing.
- Through the site's /api/* proxy: the caller the API's edge sees is the web service,
  so the web service names the visitor in X-Iceberg-Client-IP and proves it with the shared secret.

The limited route here is POST /api/classify with a bad body: a 422 still counts toward the limit.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.rate_limit import limiter

SECRET = "test-proxy-secret"
BAD_CHIP = {"band_1": [1.0], "band_2": [1.0]}


@pytest.fixture(autouse=True)
def fresh_limits():
    limiter.reset()
    get_settings.cache_clear()
    yield
    limiter.reset()
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def proxy_secret(monkeypatch):
    monkeypatch.setenv("API_PROXY_SECRET", SECRET)
    get_settings.cache_clear()


def allowed() -> int:
    return int(get_settings().classify_rate_limit.split("/")[0])


def statuses(client: TestClient, headers_for_attempt) -> list[int]:
    return [
        client.post("/api/classify", json=BAD_CHIP, headers=headers_for_attempt(i)).status_code
        for i in range(allowed() + 1)
    ]


def test_a_new_x_forwarded_for_each_time_is_still_limited(client):
    codes = statuses(client, lambda i: {"X-Forwarded-For": f"203.0.113.{i}"})
    assert codes[-1] == 429


def test_a_spoofed_x_forwarded_for_behind_cloudflare_is_still_limited(client):
    # What Render passes on when a caller sends its own X-Forwarded-For (measured 2026-12-11):
    # the caller's value, then the caller's real IP, the Cloudflare edge, and Render's balancer.
    codes = statuses(
        client,
        lambda i: {
            "X-Forwarded-For": f"203.0.113.{i},198.51.100.7, 162.158.127.24, 10.24.237.133",
            "CF-Connecting-IP": "198.51.100.7",
        },
    )
    assert codes[-1] == 429


def test_callers_with_different_cloudflare_ips_have_separate_limits(client):
    first = statuses(client, lambda i: {"CF-Connecting-IP": "198.51.100.7"})
    second = client.post(
        "/api/classify", json=BAD_CHIP, headers={"CF-Connecting-IP": "198.51.100.8"}
    )
    assert first[-1] == 429
    assert second.status_code == 422


@pytest.mark.usefixtures("proxy_secret")
def test_site_visitors_named_by_the_web_service_have_separate_limits(client):
    # Through the site every request reaches the API from the web service's address.
    def via_site(visitor: str):
        return lambda i: {
            "CF-Connecting-IP": "216.24.57.1",
            "X-Iceberg-Client-IP": visitor,
            "X-Iceberg-Proxy-Secret": SECRET,
        }

    first = statuses(client, via_site("198.51.100.7"))
    second = client.post("/api/classify", json=BAD_CHIP, headers=via_site("198.51.100.8")(0))
    assert first[-1] == 429
    assert second.status_code == 422


@pytest.mark.usefixtures("proxy_secret")
@pytest.mark.parametrize("secret", [None, "", "wrong-secret"])
def test_a_visitor_ip_without_the_secret_is_ignored(client, secret):
    def forged(i: int) -> dict[str, str]:
        headers = {"CF-Connecting-IP": "198.51.100.7", "X-Iceberg-Client-IP": f"203.0.113.{i}"}
        if secret is not None:
            headers["X-Iceberg-Proxy-Secret"] = secret
        return headers

    assert statuses(client, forged)[-1] == 429


def test_a_visitor_ip_is_ignored_when_the_api_has_no_secret(client):
    codes = statuses(
        client,
        lambda i: {
            "CF-Connecting-IP": "198.51.100.7",
            "X-Iceberg-Client-IP": f"203.0.113.{i}",
            "X-Iceberg-Proxy-Secret": "",
        },
    )
    assert codes[-1] == 429
