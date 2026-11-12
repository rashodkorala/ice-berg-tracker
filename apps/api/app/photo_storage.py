"""S3-compatible uploads for iceberg user photos."""

from __future__ import annotations

import logging
from io import BytesIO
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError

from app.config import Settings

logger = logging.getLogger(__name__)


def upload_image_bytes(settings: Settings, *, key: str, body: bytes, content_type: str) -> None:
    """Upload object with public-read ACL (bucket policy should mirror this)."""

    session = boto3.session.Session(
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.s3_region,
    )
    client = session.client("s3", endpoint_url=settings.s3_endpoint_url or None)

    extras: dict[str, str] = {
        "ContentType": content_type,
        # Public URL must be readable; many buckets use bucket policy instead of ACLs.
        "CacheControl": "public, max-age=31536000, immutable",
    }
    try:
        client.put_object(
            Bucket=settings.s3_bucket,
            Key=key,
            Body=BytesIO(body),
            **extras,
        )
    except ClientError as exc:
        logger.warning("S3 put_object failed: %s", exc)
        raise


def public_object_url(settings: Settings, key: str) -> str:
    """Return HTTPS URL for GET (no signing)."""

    safe_key = "/".join(quote(part, safe=".-_") for part in key.split("/"))
    if settings.s3_public_base_url:
        base = settings.s3_public_base_url.rstrip("/")
        return f"{base}/{safe_key}"
    return f"https://{settings.s3_bucket}.s3.{settings.s3_region}.amazonaws.com/{safe_key}"
