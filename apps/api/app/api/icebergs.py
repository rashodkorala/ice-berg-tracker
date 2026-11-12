"""/api/icebergs endpoints."""

from __future__ import annotations

from typing import Annotated

from botocore.exceptions import ClientError
from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)

from app.config import get_settings
from app.models import (
    Iceberg,
    IcebergListResponse,
    IcebergPhoto,
    Observation,
    PhotosListResponse,
    TracksResponse,
)
from app.rate_limit import limiter
from app.services import iceberg_service
from app.services.photo_service import create_photo, list_photos, read_upload_bounded

router = APIRouter(prefix="/api/icebergs", tags=["icebergs"])

_RATE = get_settings().photo_rate_limit


@router.get("", response_model=IcebergListResponse)
async def list_icebergs(
    status: str | None = Query(
        default=None,
        description="Optional status filter: tracked | grounded | disintegrated",
    ),
) -> IcebergListResponse:
    icebergs = await iceberg_service.list_icebergs(status=status)
    return IcebergListResponse(count=len(icebergs), icebergs=icebergs)


@router.get("/tracks", response_model=TracksResponse)
async def list_tracks(
    min_points: int = Query(
        default=2,
        ge=2,
        le=50,
        description="Minimum observation count per iceberg to emit a path",
    ),
) -> TracksResponse:
    """Polylines for icebergs with multiple logged positions (oldest → newest)."""
    tracks = await iceberg_service.list_tracks(min_points=min_points)
    return TracksResponse(tracks=tracks)


@router.get("/{name}/photos", response_model=PhotosListResponse)
async def get_berg_photos(
    name: str,
    limit: int = Query(
        default=24,
        ge=1,
        le=200,
        description="Maximum photos returned (server may cap)",
    ),
) -> PhotosListResponse:
    iceberg = await iceberg_service.get_iceberg(name)
    if iceberg is None:
        raise HTTPException(status_code=404, detail=f"Iceberg {name!r} not found")
    settings = get_settings()
    cap = min(limit, settings.photo_list_limit_max)
    photos = await list_photos(name, cap)
    return PhotosListResponse(photos=photos)


@router.post("/{name}/photos", response_model=IcebergPhoto, status_code=status.HTTP_201_CREATED)
@limiter.limit(_RATE)
async def post_berg_photo(
    request: Request,
    name: str,
    file: Annotated[UploadFile, File(...)],
    caption: Annotated[str | None, Form()] = None,
    nickname: Annotated[str | None, Form()] = None,
) -> IcebergPhoto:
    settings = get_settings()
    if not settings.photo_uploads_configured:
        raise HTTPException(
            status_code=503,
            detail="Photo uploads are not configured on this server (set S3 env vars).",
        )
    iceberg = await iceberg_service.get_iceberg(name)
    if iceberg is None:
        raise HTTPException(status_code=404, detail=f"Iceberg {name!r} not found")

    max_b = settings.photo_max_bytes
    try:
        raw = await read_upload_bounded(file, max_b)
    except ValueError as exc:
        msg = str(exc)
        status_code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds" in msg.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=msg) from exc

    if not raw:
        raise HTTPException(status_code=400, detail="empty upload")

    try:
        photo = await create_photo(
            iceberg_name=name,
            image_bytes=raw,
            caption=caption,
            nickname=nickname,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ClientError as exc:
        raise HTTPException(
            status_code=502,
            detail="Object storage temporarily unavailable.",
        ) from exc
    return photo


@router.get("/{name}", response_model=Iceberg)
async def get_iceberg(name: str) -> Iceberg:
    iceberg = await iceberg_service.get_iceberg(name)
    if iceberg is None:
        raise HTTPException(status_code=404, detail=f"Iceberg {name!r} not found")
    return iceberg


@router.get("/{name}/observations", response_model=list[Observation])
async def list_observations(name: str) -> list[Observation]:
    iceberg = await iceberg_service.get_iceberg(name)
    if iceberg is None:
        raise HTTPException(status_code=404, detail=f"Iceberg {name!r} not found")
    return await iceberg_service.get_observations(name)
