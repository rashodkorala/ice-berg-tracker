"""Shared SlowAPI rate limiter (imports before routers to avoid circular graphs).

Every request to the API on Render passes Cloudflare, which sets CF-Connecting-IP to the address
that connected to it and refuses requests that bring their own. X-Forwarded-For is no use: Render
keeps whatever the caller sent at its left.

Requests through the site's /api/* proxy reach the API from the website's address, so the website
names the visitor in CLIENT_IP_HEADER and proves it is the website with the secret. The website runs
on Render and on Vercel, and reads the visitor from the header its host guarantees
(apps/web/src/visitor-ip.ts): CF-Connecting-IP on Render, for the reason above, and X-Forwarded-For
on Vercel, which overwrites any value the client sent. On any other host it names no visitor.
"""

from __future__ import annotations

import hmac

from slowapi import Limiter
from starlette.requests import Request

from app.config import get_settings

CLIENT_IP_HEADER = "x-iceberg-client-ip"
PROXY_SECRET_HEADER = "x-iceberg-proxy-secret"


def _from_our_proxy(request: Request) -> bool:
    secret = get_settings().api_proxy_secret
    sent = request.headers.get(PROXY_SECRET_HEADER, "")
    return bool(secret) and hmac.compare_digest(sent.encode(), secret.encode())


def client_ip(request: Request) -> str:
    if _from_our_proxy(request) and (visitor := request.headers.get(CLIENT_IP_HEADER)):
        return visitor
    if connecting := request.headers.get("cf-connecting-ip"):
        return connecting
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=client_ip)
