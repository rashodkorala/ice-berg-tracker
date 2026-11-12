"""API tests for user iceberg photos."""

from __future__ import annotations

from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app


def _png_bytes() -> bytes:
    img = Image.new("RGB", (12, 8), color=(200, 210, 230))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    return TestClient(create_app())


def test_get_photos_404_when_berg_missing(client, monkeypatch):
    monkeypatch.setattr(
        "app.api.icebergs.iceberg_service.get_iceberg",
        AsyncMock(return_value=None),
    )
    r = client.get("/api/icebergs/unknown/photos")
    assert r.status_code == 404


def test_post_photo_503_when_storage_unconfigured(client, monkeypatch):
    from app.config import Settings

    monkeypatch.setattr(
        "app.api.icebergs.get_settings",
        lambda: Settings(
            mongodb_uri="mongodb://localhost:27017",
            mongodb_db="x",
        ),
    )
    files = {"file": ("t.png", _png_bytes(), "image/png")}
    r = client.post("/api/icebergs/x/photos", files=files)
    assert r.status_code == 503


def test_validate_rejects_non_image():
    from app.services.photo_service import validate_image_bytes

    with pytest.raises(ValueError):
        validate_image_bytes(b"not an image", max_bytes=100_000)
