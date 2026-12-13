"""Pydantic models — both wire-level (request/response) and internal domain types.

These live in a single module for Phase 1; we'll split later if they grow.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

IcebergStatus = Literal["tracked", "grounded", "disintegrated"]
# Which Copernicus detection feed saw a berg; app/data/copernicus_fetcher.py lists them.
FeedKey = Literal["iw", "ew", "rcm"]


class GeoPoint(BaseModel):
    """GeoJSON Point. Coordinates are [longitude, latitude]."""

    type: Literal["Point"] = "Point"
    coordinates: list[float] = Field(min_length=2, max_length=2)


class LatestObservation(BaseModel):
    """An iceberg's newest observation, as the iceberg endpoints return it."""

    latitude: float
    longitude: float
    observed_at: datetime
    area_sqnm: float | None = None
    length_nm: float | None = None
    width_nm: float | None = None
    source: str | None = None  # "copernicus" for current records
    feed: FeedKey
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
    source: str  # the provider, "copernicus"
    feed: FeedKey
    # Midnight UTC of the Saturday the weekly scan ended; the map shows the latest scan.
    # None only on records stored before scans were tracked.
    scan_week: datetime | None = None

    @property
    def latitude(self) -> float:
        return self.location.coordinates[1]

    @property
    def longitude(self) -> float:
        return self.location.coordinates[0]


class IcebergListResponse(BaseModel):
    count: int
    icebergs: list[Iceberg]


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


# --- Iceberg-or-ship classifier -------------------------------------------------------

CHIP_PIXELS = 75 * 75
# Backscatter in decibels. The training chips span about -46 to 35; this rejects nonsense, such as
# values that overflow float32, without second-guessing real radar.
Decibels = Annotated[float, Field(ge=-100, le=100)]


class ClassifyRequest(BaseModel):
    """One 75 by 75 radar chip in decibels, flattened row by row.

    The incidence angle is not accepted: the model was trained without it (see the model card).
    """

    model_config = ConfigDict(extra="forbid")

    band_1: list[Decibels] = Field(min_length=CHIP_PIXELS, max_length=CHIP_PIXELS)
    band_2: list[Decibels] = Field(min_length=CHIP_PIXELS, max_length=CHIP_PIXELS)


class ClassifyResponse(BaseModel):
    iceberg_probability: float
    label: Literal["iceberg", "ship"]
    model_version: str


class CvScore(BaseModel):
    """Cross-validation log loss and accuracy: mean and standard deviation across folds."""

    log_loss_mean: float
    log_loss_std: float
    accuracy_mean: float
    accuracy_std: float


class FoldScore(BaseModel):
    log_loss: float
    accuracy: float


class Baselines(BaseModel):
    prior: CvScore
    logistic: CvScore


class Confusion(BaseModel):
    """Out-of-fold predictions at a 0.5 threshold, summed over the folds."""

    ship_as_ship: int
    ship_as_iceberg: int
    iceberg_as_ship: int
    iceberg_as_iceberg: int


class VariantResult(CvScore):
    name: str
    label: str
    blocks: int
    dropout: float
    augment: bool
    diff_channel: bool
    tta: bool
    best_epochs: list[int]
    seconds: float
    confusion: Confusion


class LearningCurve(BaseModel):
    """Per-epoch loss for one fold: training chips, and the slice held back for early stopping."""

    train_loss: list[float]
    stop_loss: list[float]


class FinalTraining(BaseModel):
    chips: int
    epochs: int
    parity_max_abs_diff: float


class ModelCard(BaseModel):
    """What the served model is and how well it did, written by ml/iceberg_ml/export.py."""

    model_version: str
    trained_at: str
    onnx_sha256: str
    onnx_bytes: int
    input: str
    output: str
    final_training: FinalTraining
    synthetic_check_probability: float
    chosen_variant: str
    n_chips: int
    n_icebergs: int
    n_folds: int
    baselines: Baselines
    variants: list[VariantResult]
    chosen_folds: list[FoldScore]
    confusion: Confusion
    learning_curves: list[LearningCurve]
