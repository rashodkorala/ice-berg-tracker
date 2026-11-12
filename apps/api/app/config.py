"""Application configuration loaded from environment/.env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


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

    # Which live source to pull from:
    #   metno → Norwegian Met Institute iceberg API (NW Atlantic, weekly, live)
    #   usnic → NOAA PolarWatch ERDDAP usnic_weekly_iceberg (Antarctic)
    data_source: str = Field(default="metno", alias="DATA_SOURCE")

    erddap_server_url: str = Field(
        default="https://polarwatch.noaa.gov/erddap",
        alias="ERDDAP_SERVER_URL",
    )
    erddap_dataset_id: str = Field(
        default="usnic_weekly_iceberg",
        alias="ERDDAP_DATASET_ID",
    )

    metno_user_agent: str = Field(
        default="IcebergTracker/0.1 (https://github.com/yourusername/iceberg-tracker)",
        alias="METNO_USER_AGENT",
        description="Required by met.no API usage policy — include contact info.",
    )
    metno_ship_filter_km: float = Field(
        default=2.0,
        alias="METNO_SHIP_FILTER_KM",
        description="Drop features within this many km of a ship track (likely vessels).",
    )
    metno_weeks: int = Field(
        default=1,
        alias="METNO_WEEKS",
        description="How many past weekly scenes to fetch during seed.",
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

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def photo_uploads_configured(self) -> bool:
        return bool(self.s3_bucket and self.aws_access_key_id and self.aws_secret_access_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
