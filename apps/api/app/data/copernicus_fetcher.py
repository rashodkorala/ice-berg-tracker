"""Iceberg detections from Copernicus Marine, downloaded with the official toolbox.

Product SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007, dataset
cmems_sat-si_arc_berg-point_nrt_iw_d (DOI 10.48670/moi-00129): Sentinel-1 IW SAR
detections over the Arctic and the NW Atlantic, including Newfoundland's iceberg alley.
The toolbox needs a free Copernicus Marine login.

The dataset publishes one zipped point shapefile a day, each a 7-day rolling mosaic named
`iceberg_point_iw_mosaic_<start YYYYMMDDHHMM>-<end YYYYMMDDHHMM>.zip` and stored under
`YYYY/MM/` of its end date. We take the file whose window ends on each Saturday, so the
weekly scans do not overlap.

Detections have no persistent ID, so each gets a name from its date and position, such as
`NA-20260416-50.2134N-53.4217W`.

Copernicus reports some islands and rocks as icebergs, so detections on land are dropped.
"""
from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import copernicusmarine
import pandas as pd
import shapefile

from app.data.land_mask import LandMask
from app.models import FeedKey

logger = logging.getLogger(__name__)

SOURCE = "copernicus"


@dataclass(frozen=True)
class Feed:
    """One Copernicus point-detection dataset the seed fetches."""

    key: FeedKey
    dataset_id: str
    # Files are named `<file_prefix>_<start YYYYMMDDHHMM>-<end YYYYMMDDHHMM>.zip`.
    file_prefix: str
    label: str


FEEDS: tuple[Feed, ...] = (
    Feed(
        key="iw",
        dataset_id="cmems_sat-si_arc_berg-point_nrt_iw_d",
        file_prefix="iceberg_point_iw_mosaic",
        label="Sentinel-1 IW",
    ),
)

M_PER_NM = 1852.0
SQM_PER_SQNM = M_PER_NM * M_PER_NM


class CopernicusFetchError(RuntimeError):
    """Raised when Copernicus Marine cannot deliver any iceberg detections."""


def fetch_observations(
    *,
    weeks: int,
    ship_filter_km: float,
    land_mask: LandMask,
    username: str,
    password: str,
    today: date | None = None,
) -> pd.DataFrame:
    """Fetch the last `weeks` Saturday-ending scans, one row per detection.

    A week with no file is skipped with a warning. Raises `CopernicusFetchError` when the
    login is missing, when no week has a file, or when the files hold no detections, and
    `LandMaskError` when a detection lies outside the land mask.
    """
    if not username or not password:
        raise CopernicusFetchError(
            "Copernicus Marine login missing: set COPERNICUSMARINE_SERVICE_USERNAME and "
            "COPERNICUSMARINE_SERVICE_PASSWORD."
        )

    saturdays = _last_saturdays(weeks, today or datetime.now(UTC).date())
    frames: list[pd.DataFrame] = []
    with tempfile.TemporaryDirectory() as tmp:
        for feed in FEEDS:
            for saturday in saturdays:
                paths = _download(
                    feed.dataset_id, _mosaic_filter(feed, saturday), Path(tmp), username, password
                )
                if not paths:
                    logger.warning(
                        "No %s mosaic ends on %s; skipping that week", feed.label, saturday
                    )
                frames.extend(
                    _read_mosaic(path, feed, saturday, ship_filter_km, land_mask)
                    for path in paths
                )

    if not frames:
        raise CopernicusFetchError(
            f"No IW mosaic ends on any of {', '.join(map(str, saturdays))}."
        )
    df = pd.concat(frames, ignore_index=True)
    if df.empty:
        raise CopernicusFetchError(
            "The IW mosaics hold no detections after the ship and land filters."
        )

    # MongoDB keys observations on (name, time). Names carry 4 decimals (~11 m), so two
    # detections share a key only when the mosaic repeats one; keep one of them.
    unique = df.drop_duplicates(subset=["iceberg_name", "observed_at"]).reset_index(drop=True)
    logger.info(
        "Kept %d detections; %d more share a name and time with one of them",
        len(unique),
        len(df) - len(unique),
    )
    return unique


def _last_saturdays(weeks: int, today: date) -> list[date]:
    """The most recent Saturday on or before `today`, then each Saturday before it."""
    last = today - timedelta(days=(today.weekday() - 5) % 7)
    return [last - timedelta(weeks=i) for i in range(weeks)]


def _mosaic_filter(feed: Feed, window_end: date) -> str:
    return f"*{window_end:%Y/%m}/{feed.file_prefix}_*-{window_end:%Y%m%d}*"


def _download(
    dataset_id: str, filter: str, out_dir: Path, username: str, password: str
) -> list[Path]:
    response = copernicusmarine.get(
        dataset_id=dataset_id,
        username=username,
        password=password,
        filter=filter,
        output_directory=out_dir,
        no_directories=True,
        disable_progress_bar=True,
    )
    return [file.file_path for file in response.files]


def _read_mosaic(
    zip_path: Path, feed: Feed, scan_week: date, ship_filter_km: float, land_mask: LandMask
) -> pd.DataFrame:
    """One row per detection, dropping those within `ship_filter_km` of a ship's AIS track
    and those whose point lies on land.

    `ais_chk` is "NA" when no AIS data covered the detection, else the distance in km to
    the nearest ship. Detections that close to a ship are most likely the ship.
    """
    # The zip also holds a satcov_poly shapefile, so name the point layer explicitly.
    with shapefile.Reader(f"{zip_path}/{zip_path.stem}.shp") as reader:
        records = [record.as_dict() for record in reader.iterRecords()]

    off_ships = [
        record
        for record in records
        if record["ais_chk"] == "NA" or float(record["ais_chk"]) >= ship_filter_km
    ]
    on_land = land_mask.on_land(
        [float(record["lat"]) for record in off_ships],
        [float(record["lon"]) for record in off_ships],
    )
    rows = [
        _record_to_row(record, feed, scan_week)
        for record, land in zip(off_ships, on_land, strict=True)
        if not land
    ]
    logger.info(
        "%s scan ending %s: %d detections kept, %d dropped as ships, %d dropped as land",
        feed.label,
        scan_week,
        len(rows),
        len(records) - len(off_ships),
        int(on_land.sum()),
    )
    return pd.DataFrame(rows)


def _record_to_row(record: dict[str, Any], feed: Feed, scan_week: date) -> dict[str, Any]:
    observed_at = datetime.strptime(record["RECDAT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    lat, lon = float(record["lat"]), float(record["lon"])
    return {
        "iceberg_name": _synth_name(observed_at, lat, lon),
        "observed_at": observed_at,
        "latitude": lat,
        "longitude": lon,
        "length_nm": float(record["IA_BLN"]) / M_PER_NM,
        "width_nm": None,
        "area_sqnm": float(record["BRGARE"]) / SQM_PER_SQNM,
        "source": SOURCE,
        "feed": feed.key,
        "scan_week": scan_week,
    }


def _synth_name(observed_at: datetime, lat: float, lon: float) -> str:
    lat_s = f"{abs(lat):.4f}{'N' if lat >= 0 else 'S'}"
    lon_s = f"{abs(lon):.4f}{'E' if lon >= 0 else 'W'}"
    return f"NA-{observed_at:%Y%m%d}-{lat_s}-{lon_s}"
