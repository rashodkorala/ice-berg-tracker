"""Pydantic models — both wire-level (request/response) and internal domain types.

These live in a single module for Phase 1; we'll split later if they grow.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

IcebergStatus = Literal["tracked", "grounded", "disintegrated"]
# Which Copernicus detection feed saw a berg; app/data/copernicus_fetcher.py lists them.
FeedKey = Literal["iw", "ew", "rcm"]


def midnight_utc(day: date) -> datetime:
    """How a scan date is stored: BSON has datetimes but no dates."""
    return datetime.combine(day, time(), tzinfo=UTC)


def _date_to_midnight_utc(value: Any) -> Any:
    # A datetime is also a date, so only a bare date is widened.
    if isinstance(value, date) and not isinstance(value, datetime):
        return midnight_utc(value)
    return value


def _require_midnight_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0) or value.time() != time():
        raise ValueError(f"a scan date is midnight UTC, not {value.isoformat()}")
    return value


# The UTC date a scan's mosaic window ends, as midnight UTC. A bare date is widened.
ScanDate = Annotated[
    datetime, BeforeValidator(_date_to_midnight_utc), AfterValidator(_require_midnight_utc)
]


class ScanKey(BaseModel):
    """One scan: everything one feed published with a window ending on one UTC date."""

    model_config = ConfigDict(frozen=True)

    feed: FeedKey
    scan_date: ScanDate


class Scan(ScanKey):
    """A scan whose observations are all stored: its row in the `scans` registry.

    The row is written only after every observation of the scan, so a registered scan is
    complete and may be shown.
    """

    # The mosaic files it came from; empty for scans migrated from the weekly era.
    files: tuple[str, ...]
    # Detections stored for it, after the ship and land filters and with repeats merged.
    detections: int = Field(ge=0)
    # None for scans migrated from the weekly era, whose ingest time is not known.
    ingested_at: datetime | None

    @property
    def key(self) -> ScanKey:
        return ScanKey(feed=self.feed, scan_date=self.scan_date)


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
    # The earliest and latest stored scans of its feed that listed this detection. A
    # detection stays in a feed's daily files for one unbroken run of days, so it belongs to
    # every scan in between. The ingest sets both; None only on records stored before scans
    # were tracked.
    first_scan_date: ScanDate | None = None
    last_scan_date: ScanDate | None = None

    @property
    def latitude(self) -> float:
        return self.location.coordinates[1]

    @property
    def longitude(self) -> float:
        return self.location.coordinates[0]


class IcebergListResponse(BaseModel):
    count: int
    icebergs: list[Iceberg]
    # The scan the list is drawn from; None while no scan of the map's feed is registered.
    scan: ScanKey | None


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
