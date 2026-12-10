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
`NA-20260416-50.2134N-53.4217W`, and `link_scans` carries names from one scan to the next.
"""
from __future__ import annotations

import logging
import tempfile
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import copernicusmarine
import numpy as np
import pandas as pd
import shapefile

logger = logging.getLogger(__name__)

DATASET_ID = "cmems_sat-si_arc_berg-point_nrt_iw_d"
SOURCE = "copernicus"

M_PER_NM = 1852.0
SQM_PER_SQNM = M_PER_NM * M_PER_NM

# Maximum week-to-week travel (nm) for two detections to be the same physical iceberg.
# Newfoundland's narrowest peninsulas are ~22-32 nm wide, so 30 nm avoids most
# across-peninsula matches while still catching bergs drifting up to ~4 km/day.
MAX_LINK_DIST_NM = 30.0
# When both areas are known, a larger-to-smaller area ratio above this rejects the match:
# a 4x change in seven days is implausible for any berg above MIN_AREA_FOR_RATIO_CHECK.
MAX_AREA_RATIO = 4.0
# Smaller detections are too noisy for the area comparison.
MIN_AREA_FOR_RATIO_CHECK = 0.001  # sq nm, about 3,430 m²
_EARTH_RADIUS_NM = 3440.065
# Rows of the current scan compared against the whole previous scan at once.
LINK_BLOCK_ROWS = 512


class CopernicusFetchError(RuntimeError):
    """Raised when Copernicus Marine cannot deliver any iceberg detections."""


def fetch_observations(
    *,
    weeks: int,
    ship_filter_km: float,
    username: str,
    password: str,
    today: date | None = None,
) -> pd.DataFrame:
    """Fetch the last `weeks` Saturday-ending scans, linked across weeks.

    A week with no file is skipped with a warning. Raises `CopernicusFetchError` when the
    login is missing, when no week has a file, or when the files hold no detections.
    """
    if not username or not password:
        raise CopernicusFetchError(
            "Copernicus Marine login missing: set COPERNICUSMARINE_SERVICE_USERNAME and "
            "COPERNICUSMARINE_SERVICE_PASSWORD."
        )

    saturdays = _last_saturdays(weeks, today or datetime.now(UTC).date())
    frames: list[pd.DataFrame] = []
    with tempfile.TemporaryDirectory() as tmp:
        for saturday in saturdays:
            paths = _download(_mosaic_filter(saturday), Path(tmp), username, password)
            if not paths:
                logger.warning("No IW mosaic ends on %s; skipping that week", saturday)
            frames.extend(_read_mosaic(path, saturday, ship_filter_km) for path in paths)

    if not frames:
        raise CopernicusFetchError(
            f"No IW mosaic ends on any of {', '.join(map(str, saturdays))}."
        )
    df = pd.concat(frames, ignore_index=True)
    if df.empty:
        raise CopernicusFetchError("The IW mosaics hold no detections after the ship filter.")

    # MongoDB keys observations on (name, time). Names carry 4 decimals (~11 m), so two
    # detections share a key only when the mosaic repeats one; keep one of them.
    unique = df.drop_duplicates(subset=["iceberg_name", "observed_at"]).reset_index(drop=True)
    logger.info(
        "Kept %d detections; %d more share a name and time with one of them",
        len(unique),
        len(df) - len(unique),
    )
    return link_scans(unique)


def _last_saturdays(weeks: int, today: date) -> list[date]:
    """The most recent Saturday on or before `today`, then each Saturday before it."""
    last = today - timedelta(days=(today.weekday() - 5) % 7)
    return [last - timedelta(weeks=i) for i in range(weeks)]


def _mosaic_filter(window_end: date) -> str:
    return f"*{window_end:%Y/%m}/iceberg_point_iw_mosaic_*-{window_end:%Y%m%d}*"


def _download(filter: str, out_dir: Path, username: str, password: str) -> list[Path]:
    response = copernicusmarine.get(
        dataset_id=DATASET_ID,
        username=username,
        password=password,
        filter=filter,
        output_directory=out_dir,
        no_directories=True,
        disable_progress_bar=True,
    )
    return [file.file_path for file in response.files]


def _read_mosaic(zip_path: Path, scan_week: date, ship_filter_km: float) -> pd.DataFrame:
    """One row per detection, dropping those within `ship_filter_km` of a ship's AIS track.

    `ais_chk` is "NA" when no AIS data covered the detection, else the distance in km to
    the nearest ship. Detections that close to a ship are most likely the ship.
    """
    # The zip also holds a satcov_poly shapefile, so name the point layer explicitly.
    with shapefile.Reader(f"{zip_path}/{zip_path.stem}.shp") as reader:
        records = [record.as_dict() for record in reader.iterRecords()]

    rows = [
        _record_to_row(record, scan_week)
        for record in records
        if record["ais_chk"] == "NA" or float(record["ais_chk"]) >= ship_filter_km
    ]
    logger.info(
        "Scan ending %s: %d detections, %d dropped as ships",
        scan_week,
        len(rows),
        len(records) - len(rows),
    )
    return pd.DataFrame(rows)


def _record_to_row(record: dict[str, Any], scan_week: date) -> dict[str, Any]:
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
        "scan_week": scan_week,
    }


def _synth_name(observed_at: datetime, lat: float, lon: float) -> str:
    lat_s = f"{abs(lat):.4f}{'N' if lat >= 0 else 'S'}"
    lon_s = f"{abs(lon):.4f}{'E' if lon >= 0 else 'W'}"
    return f"NA-{observed_at:%Y%m%d}-{lat_s}-{lon_s}"


def link_scans(df: pd.DataFrame, max_dist_nm: float = MAX_LINK_DIST_NM) -> pd.DataFrame:
    """Link the same physical iceberg across consecutive weekly scans.

    Scans are the `scan_week` groups. Each detection in a scan is matched to the nearest
    unmatched detection of the scan before it (greedy, one-to-one) and inherits its name,
    so MongoDB upserts merge them into one tracked berg with a drift path. Detections in
    the same scan are never linked to each other.

    Adds a boolean `_linked` column, which the parser turns into `Observation.data_note`.
    """
    df = df.copy()
    df["_linked"] = False
    scans = sorted(df["scan_week"].unique())

    for prev_scan, curr_scan in pairwise(scans):
        prev = df.index[df["scan_week"] == prev_scan]
        curr = df.index[df["scan_week"] == curr_scan]
        dist, c_pos, p_pos = _candidate_pairs(df.loc[curr], df.loc[prev], max_dist_nm)

        used_prev: set[int] = set()
        used_curr: set[int] = set()
        for k in np.lexsort((p_pos, c_pos, dist)):
            c_idx, p_idx = curr[c_pos[k]], prev[p_pos[k]]
            if c_idx in used_curr or p_idx in used_prev:
                continue
            df.loc[c_idx, "iceberg_name"] = df.loc[p_idx, "iceberg_name"]
            df.loc[c_idx, "_linked"] = True
            used_curr.add(c_idx)
            used_prev.add(p_idx)

    logger.info("Linked %d detections to the previous scan", int(df["_linked"].sum()))
    return df


def _candidate_pairs(
    curr: pd.DataFrame, prev: pd.DataFrame, max_dist_nm: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(distance, curr position, prev position) of every pair that may be the same berg.

    Summer scans hold over 13,000 detections, so the full distance matrix would need
    gigabytes; `curr` is compared in blocks of LINK_BLOCK_ROWS rows instead.
    """
    p_lat = prev["latitude"].to_numpy(float)[None, :]
    p_lon = prev["longitude"].to_numpy(float)[None, :]
    p_area = prev["area_sqnm"].to_numpy(float)[None, :]
    c_lat = curr["latitude"].to_numpy(float)[:, None]
    c_lon = curr["longitude"].to_numpy(float)[:, None]
    c_area = curr["area_sqnm"].to_numpy(float)[:, None]

    dists, c_parts, p_parts = [], [], []
    for start in range(0, len(curr), LINK_BLOCK_ROWS):
        rows = slice(start, start + LINK_BLOCK_ROWS)
        dist = _great_circle_nm(c_lat[rows], c_lon[rows], p_lat, p_lon)
        both_sized = (c_area[rows] > MIN_AREA_FOR_RATIO_CHECK) & (p_area > MIN_AREA_FOR_RATIO_CHECK)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.maximum(c_area[rows], p_area) / np.minimum(c_area[rows], p_area)
        c_pos, p_pos = np.nonzero((dist <= max_dist_nm) & ~(both_sized & (ratio > MAX_AREA_RATIO)))
        dists.append(dist[c_pos, p_pos])
        c_parts.append(c_pos + start)
        p_parts.append(p_pos)

    if not dists:
        empty = np.empty(0, dtype=int)
        return np.empty(0), empty, empty
    return np.concatenate(dists), np.concatenate(c_parts), np.concatenate(p_parts)


def _great_circle_nm(
    lat1: np.ndarray, lon1: np.ndarray, lat2: np.ndarray, lon2: np.ndarray
) -> np.ndarray:
    """Equirectangular approximation of great-circle distance in nautical miles."""
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    cos_mid = np.cos((phi1 + phi2) / 2.0)
    dlam = np.radians(lon2 - lon1)
    return _EARTH_RADIUS_NM * np.sqrt((phi2 - phi1) ** 2 + (cos_mid * dlam) ** 2)
