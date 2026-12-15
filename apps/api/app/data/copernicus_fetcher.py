"""Iceberg detections from Copernicus Marine, downloaded with the official toolbox.

Product SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007 (DOI 10.48670/moi-00129) has three
point-detection datasets, the feeds in FEEDS: Sentinel-1 IW, Sentinel-1 EW and the
RADARSAT Constellation. They cover the Arctic and the NW Atlantic, including
Newfoundland's iceberg alley; EW and RADARSAT see only the bigger bergs. The toolbox needs
a free Copernicus Marine login.

Each dataset publishes one zipped point shapefile a day, a mosaic of the latest look at
each area over the last few days (7 for IW, about 4 for the others), named
`<file prefix>_<start YYYYMMDDHHMM>-<end YYYYMMDDHHMM>.zip` and stored under `YYYY/MM/`
of its end date, usually on the day its window ends and sometimes days later. A scan is
everything one feed published with a window ending on one UTC date: usually one file,
sometimes two (RADARSAT, 13 dates in 2026, published within 32 minutes of each other), and
none on a gap day. The seed says which scans to fetch; this module never reads the
database.

Detections have no persistent ID, so each gets a name from its date and position, such as
`NA-20260416-50.2134N-53.4217W`.

Copernicus reports some islands and rocks as icebergs, so detections on land are dropped,
and so are detections at the fixed targets (unmapped rocks, shoals, structures) listed in
app/data/fixed_targets.json.
"""
from __future__ import annotations

import logging
import tempfile
import zipfile
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import copernicusmarine
import pandas as pd
import shapefile

from app.data.fixed_targets import FixedTargetList
from app.data.land_mask import LandMask
from app.models import FeedKey, ScanKey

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
    Feed(
        key="ew",
        dataset_id="cmems_sat-si_arc_berg-point_nrt_ew_d",
        file_prefix="iceberg_point_ew_mosaic",
        label="Sentinel-1 EW",
    ),
    Feed(
        key="rcm",
        dataset_id="cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr",
        file_prefix="iceberg_point_rcmln_mosaic",
        label="RADARSAT Constellation",
    ),
)
FEED_BY_KEY: dict[FeedKey, Feed] = {feed.key: feed for feed in FEEDS}

M_PER_NM = 1852.0
SQM_PER_SQNM = M_PER_NM * M_PER_NM


class CopernicusFetchError(RuntimeError):
    """Raised when Copernicus Marine cannot be reached, or a file it sent cannot be read."""


@dataclass(frozen=True)
class CopernicusLogin:
    """A Copernicus Marine login; making one without both parts raises.

    Neither part is in its repr, so a log line or traceback that prints one leaks neither:
    the username can be an email address.
    """

    username: str = field(repr=False)
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.username or not self.password:
            raise CopernicusFetchError(
                "Copernicus Marine login missing: set COPERNICUSMARINE_SERVICE_USERNAME and "
                "COPERNICUSMARINE_SERVICE_PASSWORD."
            )


@dataclass(frozen=True)
class FetchedScan:
    """One scan's detections, one row each, and the names of the files they came from."""

    files: tuple[str, ...]
    observations: pd.DataFrame


def lookback_dates(today: date, days: int) -> list[date]:
    """The `days` UTC dates ending `today`, oldest first."""
    return [today - timedelta(days=back) for back in range(days - 1, -1, -1)]


def scans_to_fetch(dates: list[date], registered: Collection[ScanKey]) -> list[ScanKey]:
    """Each feed's scan for each of `dates` that is not in `registered`, oldest first."""
    wanted = (ScanKey(feed=feed.key, scan_date=day) for day in dates for feed in FEEDS)
    return [scan for scan in wanted if scan not in registered]


def fetch_scan(
    scan: ScanKey,
    *,
    ship_filter_km: float,
    land_mask: LandMask,
    fixed_targets: FixedTargetList,
    login: CopernicusLogin,
) -> FetchedScan | None:
    """Download and read one scan, one row per detection kept; None when no file ends that
    date, because it is not published yet or the feed skipped the day.

    Two files ending the same date form one scan: their detections are merged. Raises
    `CopernicusFetchError` when the download or a file fails, and `LandMaskError` when a
    detection lies outside the land mask.
    """
    feed = FEED_BY_KEY[scan.feed]
    day = scan.scan_date.date()
    with tempfile.TemporaryDirectory() as tmp:
        paths = _download(feed.dataset_id, _mosaic_filter(feed, day), Path(tmp), login)
        frames = [
            _read_mosaic(path, feed, ship_filter_km, land_mask, fixed_targets) for path in paths
        ]
    if not paths:
        return None

    df = pd.concat(frames, ignore_index=True)
    # MongoDB keys observations on (name, time). Names carry 4 decimals (~11 m), so two
    # detections share a key only when the files repeat one; keep one of them.
    unique = (
        df if df.empty else df.drop_duplicates(subset=["iceberg_name", "observed_at"])
    ).reset_index(drop=True)
    logger.info(
        "%s scan ending %s: %d detections from %d files, %d repeats merged",
        feed.label,
        day,
        len(unique),
        len(paths),
        len(df) - len(unique),
    )
    return FetchedScan(files=tuple(sorted(path.name for path in paths)), observations=unique)


def _mosaic_filter(feed: Feed, window_end: date) -> str:
    return f"*{window_end:%Y/%m}/{feed.file_prefix}_*-{window_end:%Y%m%d}*"


def _download(dataset_id: str, filter: str, out_dir: Path, login: CopernicusLogin) -> list[Path]:
    try:
        response = copernicusmarine.get(
            dataset_id=dataset_id,
            username=login.username,
            password=login.password,
            filter=filter,
            output_directory=out_dir,
            no_directories=True,
            disable_progress_bar=True,
        )
    # The toolbox raises plain exceptions of its own and of the HTTP and S3 clients under
    # it, with no common base, so any failure of this one call is a failed download.
    except Exception as exc:
        raise CopernicusFetchError(f"Download of {dataset_id} {filter} failed: {exc}") from exc
    return [file.file_path for file in response.files]


def _read_mosaic(
    zip_path: Path,
    feed: Feed,
    ship_filter_km: float,
    land_mask: LandMask,
    fixed_targets: FixedTargetList,
) -> pd.DataFrame:
    """One row per detection, dropping those within `ship_filter_km` of a ship's AIS track,
    those whose point lies on land, and those at a listed fixed target.

    `ais_chk` is "NA" when no AIS data covered the detection, else the distance in km to
    the nearest ship. Detections that close to a ship are most likely the ship.
    """
    try:
        # The zip also holds a satcov_poly shapefile, so name the point layer explicitly.
        with shapefile.Reader(f"{zip_path}/{zip_path.stem}.shp") as reader:
            records = [record.as_dict() for record in reader.iterRecords()]
        off_ships = [
            _record_to_row(record, feed)
            for record in records
            if record["ais_chk"] == "NA" or float(record["ais_chk"]) >= ship_filter_km
        ]
    except (shapefile.ShapefileException, zipfile.BadZipFile, OSError, KeyError, ValueError) as exc:
        raise CopernicusFetchError(f"Cannot read {zip_path.name}: {exc!r}") from exc

    lat = [row["latitude"] for row in off_ships]
    lon = [row["longitude"] for row in off_ships]
    on_land = land_mask.on_land(lat, lon)
    at_fixed_target = fixed_targets.near_fixed_target(lat, lon) & ~on_land
    rows = [row for row, drop in zip(off_ships, on_land | at_fixed_target, strict=True) if not drop]
    logger.info(
        "%s %s: %d detections kept, %d dropped as ships, %d dropped as land, "
        "%d dropped as fixed targets",
        feed.label,
        zip_path.name,
        len(rows),
        len(records) - len(off_ships),
        int(on_land.sum()),
        int(at_fixed_target.sum()),
    )
    return pd.DataFrame(rows)


def _record_to_row(record: dict[str, Any], feed: Feed) -> dict[str, Any]:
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
    }


def _synth_name(observed_at: datetime, lat: float, lon: float) -> str:
    lat_s = f"{abs(lat):.4f}{'N' if lat >= 0 else 'S'}"
    lon_s = f"{abs(lon):.4f}{'E' if lon >= 0 else 'W'}"
    return f"NA-{observed_at:%Y%m%d}-{lat_s}-{lon_s}"
