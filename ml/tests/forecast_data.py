"""Detections, extracted month files and cell-week tables in the shapes the forecast reads."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from iceberg_forecast.cleaning import EARTH_RADIUS_M
from iceberg_forecast.fetch import Month, month_files
from iceberg_forecast.raw import DETECTIONS_SCHEMA, FRAMES_SCHEMA
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name, cell_south, cell_west
from iceberg_forecast.table import TABLE_SCHEMA

METRES_PER_DEGREE = EARTH_RADIUS_M * math.pi / 180


def moved(lat: float, lon: float, north_m: float = 0.0, east_m: float = 0.0) -> tuple[float, float]:
    """The point `north_m` metres north and `east_m` metres east of (lat, lon)."""
    return (
        lat + north_m / METRES_PER_DEGREE,
        lon + east_m / (METRES_PER_DEGREE * math.cos(math.radians(lat))),
    )


@dataclass(frozen=True)
class Dot:
    observed_at: datetime
    lat: float
    lon: float
    ais_km: float | None = None
    icedist_km: float | None = 50.0


def detections(dots: Iterable[Dot]) -> pd.DataFrame:
    """Detections in DETECTIONS_SCHEMA, with plausible values where a test sets none."""
    rows = [
        {
            "observed_at": dot.observed_at,
            "lat": dot.lat,
            "lon": dot.lon,
            "length_m": 90.0,
            "area_m2": 5000.0,
            "sig_hh": 150.0,
            "sig_hv": 120.0,
            "ib_score": 200.0,
            "icedist_km": dot.icedist_km,
            "ais_km": dot.ais_km,
            "sat": "Sentinel-1A",
        }
        for dot in dots
    ]
    table = pa.Table.from_pylist(rows, schema=DETECTIONS_SCHEMA)
    return table.to_pandas()


def frames_with_passes(times: Iterable[datetime]) -> pd.DataFrame:
    """Each time as a frame of its own pass, for rules that only need a detection's pass."""
    frame_times = pd.Series(pd.to_datetime(sorted(set(times)), utc=True))
    return pd.DataFrame({"frame_time": frame_times, "pass_start": frame_times})


def write_extracted(
    out_dir: Path,
    month: Month,
    dots: Iterable[Dot] | pd.DataFrame,
    frames: Mapping[datetime, shapely.Geometry],
    zip_windows: Iterable[tuple[str, str]],
) -> None:
    """A fetched month's files: detections, frames and the `.done` naming its zips, each zip
    given by its window's start and end stamps, `YYYYMMDDHHMM`. `dots` may already be
    detections in DETECTIONS_SCHEMA."""
    files = month_files(out_dir, month)
    files.done.parent.mkdir(parents=True, exist_ok=True)
    rows = dots if isinstance(dots, pd.DataFrame) else detections(dots)
    pq.write_table(
        pa.Table.from_pandas(rows, schema=DETECTIONS_SCHEMA, preserve_index=False),
        files.detections,
    )
    times = sorted(frames)
    pq.write_table(
        pa.table(
            {"frame_time": times, "geometry": [shapely.to_wkb(frames[t]) for t in times]},
            schema=FRAMES_SCHEMA,
        ),
        files.frames,
    )
    files.done.write_text(
        "".join(f"iceberg_point_iw_mosaic_{start}-{end}.zip\n" for start, end in zip_windows)
    )


def dense_table(
    weeks_by_year: Mapping[int, Iterable[int]],
    rate: Callable[[int, int, int, int], float],
    looks: float = 1.0,
) -> pd.DataFrame:
    """A cell-week table holding every cell of the forecast region in the given weeks, as the
    table step writes it. `rate(year, week, row, col)` gives each rate; a NaN rate is a cell
    not imaged that week (no looks, no dots)."""
    rows = []
    for year, weeks in weeks_by_year.items():
        for week in weeks:
            for row, col in zip(REGION_ROWS.tolist(), REGION_COLS.tolist(), strict=True):
                value = rate(year, week, row, col)
                imaged = not np.isnan(value)
                rows.append(
                    {
                        "cell": cell_name(row, col),
                        "cell_lat": float(cell_south(row)),
                        "cell_lon": float(cell_west(col)),
                        "iso_year": year,
                        "iso_week": week,
                        "looks": looks if imaged else 0.0,
                        "dots": round(value * looks) if imaged else 0,
                        "rate": value if imaged else None,
                        "icedist_median_km": 40.0 if imaged and value > 0 else None,
                        "ice_edge_share": 0.25 if imaged and value > 0 else None,
                    }
                )
    return pa.Table.from_pylist(rows, schema=TABLE_SCHEMA).to_pandas()


# The weeks and years of a random table: 2026 is in it, as in the real table.
RANDOM_WEEKS = range(10, 16)
RANDOM_YEARS = range(2020, 2027)


def random_table(seed: int) -> pd.DataFrame:
    """A table of every region cell in RANDOM_WEEKS of RANDOM_YEARS, 30% of them not imaged and
    the rest with a skewed rate, as counts are."""
    random = np.random.default_rng(seed)
    return dense_table(
        {year: RANDOM_WEEKS for year in RANDOM_YEARS},
        lambda *_: np.nan if random.random() < 0.3 else float(random.gamma(0.4, 3.0)),
    )


def changed_years(table: pd.DataFrame, years: list[int], seed: int) -> pd.DataFrame:
    """The table with every value of `years` redrawn."""
    random = np.random.default_rng(seed)
    changed = table.copy()
    rows = changed["iso_year"].isin(years)
    n = int(rows.sum())
    changed.loc[rows, "rate"] = random.gamma(2.0, 5.0, n)
    changed.loc[rows, "looks"] = random.uniform(0.5, 3.0, n)
    changed.loc[rows, "dots"] = random.integers(0, 50, n)
    changed.loc[rows, "icedist_median_km"] = random.uniform(0, 300, n)
    changed.loc[rows, "ice_edge_share"] = random.uniform(0, 1, n)
    return changed
