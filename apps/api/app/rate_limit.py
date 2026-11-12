"""Shared SlowAPI rate limiter (imports before routers to avoid circular graphs)."""

from __future__ import annotations

from slowapi import Limiter
from starlette.requests import Request


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=_client_ip)
