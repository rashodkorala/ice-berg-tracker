"""Application configuration loaded from environment/.env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
API_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Typed settings. Values come from env vars or the repo-root `.env` file."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", Path.cwd() / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mongodb_uri: str = Field(
        default="mongodb://localhost:27017",
        alias="MONGODB_URI",
        description="MongoDB Atlas SRV connection string.",
    )
    mongodb_db: str = Field(default="iceberg_tracker", alias="MONGODB_DB")

    # Copernicus Marine login for the seed (free at https://data.marine.copernicus.eu/register).
    copernicusmarine_service_username: str = Field(
        default="", alias="COPERNICUSMARINE_SERVICE_USERNAME"
    )
    copernicusmarine_service_password: str = Field(
        default="", alias="COPERNICUSMARINE_SERVICE_PASSWORD"
    )
    scan_lookback_days: int = Field(
        default=7,
        ge=1,
        alias="SCAN_LOOKBACK_DAYS",
        description="How many UTC dates, ending today, the seed looks over for scans it has "
        "not stored yet.",
    )
    ship_filter_km: float = Field(
        default=2.0,
        ge=0,
        alias="SHIP_FILTER_KM",
        description="Drop detections within this many km of a ship's AIS track.",
    )
    land_mask_path: Path = Field(
        default=API_ROOT / "data" / "land_mask.parquet",
        alias="LAND_MASK_PATH",
        description="Land mask from scripts/build_land_mask.py; the seed needs it to drop "
        "detections on land.",
    )
    fixed_targets_path: Path = Field(
        default=API_ROOT / "app" / "data" / "fixed_targets.json",
        alias="FIXED_TARGETS_PATH",
        description="Fixed target list from scripts/find_fixed_targets.py, committed with the "
        "code; the seed needs it to drop detections at rocks and structures the land mask "
        "misses.",
    )

    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # User photo uploads (S3-compatible; optional — omit to disable POST /photos)
    aws_access_key_id: str = Field(default="", alias="AWS_ACCESS_KEY_ID")
    aws_secret_access_key: str = Field(default="", alias="AWS_SECRET_ACCESS_KEY")
    s3_bucket: str = Field(default="", alias="S3_BUCKET")
    s3_region: str = Field(default="us-east-1", alias="S3_REGION")
    s3_endpoint_url: str | None = Field(default=None, alias="S3_ENDPOINT_URL")
    s3_public_base_url: str = Field(
        default="",
        alias="S3_PUBLIC_BASE_URL",
        description="Public origin for image URLs (e.g. R2 custom domain or CloudFront).",
    )
    s3_key_prefix: str = Field(default="iceberg-photos", alias="S3_KEY_PREFIX")
    photo_max_bytes: int = Field(default=5_242_880, alias="PHOTO_MAX_BYTES")
    photo_list_limit_max: int = Field(default=50, ge=1, le=200, alias="PHOTO_LIST_LIMIT_MAX")
    photo_rate_limit: str = Field(default="8/minute", alias="PHOTO_RATE_LIMIT")
    classify_rate_limit: str = Field(default="30/minute", alias="CLASSIFY_RATE_LIMIT")
    api_proxy_secret: str = Field(
        default="",
        alias="API_PROXY_SECRET",
        description="Shared with the web service, whose /api/* proxy names each visitor's IP.",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def photo_uploads_configured(self) -> bool:
        return bool(self.s3_bucket and self.aws_access_key_id and self.aws_secret_access_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
