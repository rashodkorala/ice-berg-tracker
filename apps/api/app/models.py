"""Pydantic models — both wire-level (request/response) and internal domain types.

These live in a single module for Phase 1; we'll split later if they grow.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

IcebergStatus = Literal["tracked", "grounded", "disintegrated"]


class GeoPoint(BaseModel):
    """GeoJSON Point. Coordinates are [longitude, latitude]."""

    type: Literal["Point"] = "Point"
    coordinates: list[float] = Field(min_length=2, max_length=2)


class LatestObservation(BaseModel):
    """Denormalized sub-document on the iceberg record for fast list queries."""

    latitude: float
    longitude: float
    observed_at: datetime
    area_sqnm: float | None = None
    length_nm: float | None = None
    width_nm: float | None = None
    source: str | None = None  # "copernicus" for current records
    data_note: str | None = None  # human-readable data-quality caveat for the UI
    scan_week: datetime | None = None  # see Observation.scan_week


class Iceberg(BaseModel):
    """Wire representation of a single iceberg (returned by the API)."""

    model_config = ConfigDict(populate_by_name=True)

    name: str
    status: IcebergStatus = "tracked"
    source_glacier: str | None = None
    original_calving_date: datetime | None = None
    latest_observation: LatestObservation | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class Observation(BaseModel):
    """Single observation of an iceberg at a moment in time."""

    iceberg_name: str
    observed_at: datetime
    location: GeoPoint
    length_nm: float | None = None
    width_nm: float | None = None
    area_sqnm: float | None = None
    source: str
    data_note: str | None = None  # human-readable data-quality caveat for the UI
    # Midnight UTC of the Saturday the weekly scan ended; the map shows the latest scan.
    # None only on records stored before scans were tracked.
    scan_week: datetime | None = None
    raw_data: dict[str, Any] | None = None

    @property
    def latitude(self) -> float:
        return self.location.coordinates[1]

    @property
    def longitude(self) -> float:
        return self.location.coordinates[0]


class IcebergListResponse(BaseModel):
    count: int
    icebergs: list[Iceberg]


class TrackPoint(BaseModel):
    """Ordered vertex along an iceberg drift path."""

    latitude: float
    longitude: float
    observed_at: datetime


class IcebergTrack(BaseModel):
    """Observations for one iceberg sorted oldest → newest (two or more points)."""

    iceberg_name: str
    points: list[TrackPoint]


class TracksResponse(BaseModel):
    tracks: list[IcebergTrack]


class IcebergPhoto(BaseModel):
    """User-submitted sighting photograph stored in object storage."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    iceberg_name: str
    url: str
    content_type: str
    byte_size: int
    caption: str | None = None
    nickname: str | None = None
    created_at: datetime


class PhotosListResponse(BaseModel):
    photos: list[IcebergPhoto]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    db: Literal["connected", "disconnected", "unknown"] = "unknown"
