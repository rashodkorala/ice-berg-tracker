"""User-submitted iceberg photos — MongoDB metadata + S3 body."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from fastapi import UploadFile
from PIL import Image

from app.config import get_settings
from app.db import photos_collection
from app.models import IcebergPhoto
from app.photo_storage import public_object_url, upload_image_bytes

logger = logging.getLogger(__name__)

_ALLOWED_MIME = frozenset({"image/jpeg", "image/png", "image/webp"})
_MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_CAPTION_MAX = 500
_NICKNAME_MAX = 80
_WHITESPACE = re.compile(r"\s+")


async def read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read entire upload enforcing a strict byte ceiling."""

    chunks: list[bytes] = []
    total = 0
    while True:
        block = await upload.read(8192)
        if not block:
            break
        total += len(block)
        if total > max_bytes:
            raise ValueError(f"payload exceeds {max_bytes} bytes")
        chunks.append(block)
    return b"".join(chunks)


def _truncate(s: str, max_len: int) -> str:
    t = _WHITESPACE.sub(" ", s.strip())
    if len(t) <= max_len:
        return t
    return t[: max_len - 1].rstrip() + "…"


def validate_image_bytes(data: bytes, *, max_bytes: int) -> tuple[str, int, int]:
    """Return (mime, width, height) or raise ValueError."""

    if len(data) > max_bytes:
        raise ValueError(f"file exceeds {max_bytes} bytes")
    if len(data) < 32:
        raise ValueError("file too small to be an image")

    try:
        with Image.open(BytesIO(data)) as im:
            im.verify()
        with Image.open(BytesIO(data)) as im2:
            im2.load()
            fmt = im2.format or ""
            w, h = im2.size
    except Exception as exc:
        raise ValueError("invalid image") from exc

    mime_map = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
    mime = mime_map.get(fmt)
    if mime is None or mime not in _ALLOWED_MIME:
        raise ValueError("unsupported image type (use JPEG, PNG, or WebP)")

    return mime, int(w), int(h)


async def list_photos(iceberg_name: str, limit: int) -> list[IcebergPhoto]:
    coll = photos_collection()
    cursor = coll.find({"iceberg_name": iceberg_name}).sort("created_at", -1).limit(limit)
    rows: list[IcebergPhoto] = []
    async for doc in cursor:
        rows.append(_doc_to_photo(doc))
    return rows


async def create_photo(
    *,
    iceberg_name: str,
    image_bytes: bytes,
    caption: str | None,
    nickname: str | None,
) -> IcebergPhoto:
    settings = get_settings()
    if not settings.photo_uploads_configured:
        raise RuntimeError("photo uploads are not configured")

    max_b = settings.photo_max_bytes
    mime, _w, _h = validate_image_bytes(image_bytes, max_bytes=max_b)
    ext = _MIME_EXT[mime]
    key = f"{settings.s3_key_prefix.strip('/')}/{uuid.uuid4().hex}.{ext}"

    cap = _truncate(caption, _CAPTION_MAX) if caption else None
    nic = _truncate(nickname, _NICKNAME_MAX) if nickname else None
    if cap == "":
        cap = None
    if nic == "":
        nic = None

    await asyncio.to_thread(
        upload_image_bytes,
        settings,
        key=key,
        body=image_bytes,
        content_type=mime,
    )
    url = public_object_url(settings, key)
    now = datetime.now(UTC)

    doc: dict[str, Any] = {
        "iceberg_name": iceberg_name,
        "url": url,
        "s3_key": key,
        "content_type": mime,
        "byte_size": len(image_bytes),
        "caption": cap,
        "nickname": nic,
        "created_at": now,
    }
    result = await photos_collection().insert_one(doc)
    doc["_id"] = result.inserted_id
    return _doc_to_photo(doc)


def _doc_to_photo(doc: dict[str, Any]) -> IcebergPhoto:
    raw = dict(doc)
    oid = raw.pop("_id", None)
    raw.pop("s3_key", None)
    photo_id = str(oid) if oid is not None else ""
    return IcebergPhoto(id=photo_id, **raw)
