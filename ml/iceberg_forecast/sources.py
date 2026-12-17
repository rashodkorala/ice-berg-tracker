"""Read what the table is built from: the fetch's extracted months and the API's fixed targets.

Every file is checked here, where it enters, so the rules downstream trust their inputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from iceberg_forecast.raw import DEDUP_KEY, DETECTIONS_SCHEMA, FRAMES_SCHEMA

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXED_TARGETS_PATH = REPO_ROOT / "apps" / "api" / "app" / "data" / "fixed_targets.json"

_DONE_NAME = re.compile(r"iw_(\d{4})(\d{2})\.done")
_ZIP_WINDOW = re.compile(r"iceberg_point_iw_mosaic_(\d{12})-(\d{12})\.zip")


class SourceError(ValueError):
    """An input file is missing, lacks a column the table needs, or holds an unreadable value."""


@dataclass(frozen=True)
class Extracts:
    """Every extracted month merged, each frame and detection once (rule F5)."""

    # The columns of DETECTIONS_SCHEMA.
    detections: pd.DataFrame
    # `frame_time` and `geometry`, a shapely polygon in degrees, simplified as asked.
    frames: pd.DataFrame
    # Per year, the window its `.done` files' zips span (rule F10).
    windows: dict[int, Window]


@dataclass(frozen=True)
class Window:
    """From the window start of the first zip to the window end of the last."""

    start: datetime
    end: datetime

    def merge(self, other: Window) -> Window:
        return Window(start=min(self.start, other.start), end=max(self.end, other.end))


@dataclass(frozen=True)
class FixedTarget:
    lat: float
    lon: float


def read_extracts(extracted_dir: Path, simplify_tolerance_deg: float) -> Extracts:
    """The months under `extracted_dir` that have a `.done` file.

    Stops when a year's months have a gap or a `.done` file names no zip (rule F11): either
    would make a month of unfetched files read as a month the radar did not image.

    Frame outlines are simplified by `simplify_tolerance_deg` as they are read, which keeps a
    year of 2026 frames to a few hundred MB.
    """
    done_files = sorted(
        path for path in extracted_dir.glob("iw_*.done") if _DONE_NAME.fullmatch(path.name)
    )
    if not done_files:
        raise SourceError(f"{extracted_dir} holds no extracted month (no iw_YYYYMM.done file)")
    _check_no_month_missing(done_files)

    detection_parts: list[pd.DataFrame] = []
    frame_parts: list[pd.DataFrame] = []
    windows: dict[int, Window] = {}
    for done in done_files:
        year, _ = _done_month(done)
        window = _zips_window(done)
        windows[year] = window.merge(windows[year]) if year in windows else window
        stem = done.name.removesuffix(".done")
        detection_parts.append(
            _read_parquet(extracted_dir / f"{stem}_detections.parquet", DETECTIONS_SCHEMA)
        )
        frames = _read_parquet(extracted_dir / f"{stem}_frames.parquet", FRAMES_SCHEMA)
        geometry = shapely.from_wkb(frames["geometry"].to_numpy())
        frames["geometry"] = shapely.simplify(
            geometry, simplify_tolerance_deg, preserve_topology=True
        )
        frame_parts.append(frames)

    detections = (
        pd.concat(detection_parts, ignore_index=True)
        .drop_duplicates(subset=DEDUP_KEY)
        .sort_values(DEDUP_KEY, ignore_index=True)
    )
    frames = pd.concat(frame_parts, ignore_index=True)
    merged = frames.groupby("frame_time", sort=True)["geometry"].agg(_union).reset_index()
    return Extracts(detections=detections, frames=merged, windows=windows)


def read_fixed_targets(path: Path) -> list[FixedTarget]:
    """The targets of the API's fixed target list (format version 1)."""
    try:
        document = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"Cannot read the fixed targets in {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("format_version") != 1:
        raise SourceError(f"{path} is not a format_version 1 fixed target list")
    try:
        return [
            FixedTarget(lat=float(target["latitude"]), lon=float(target["longitude"]))
            for target in document["targets"]
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise SourceError(f"{path}: unreadable target: {exc!r}") from exc


def _done_month(done: Path) -> tuple[int, int]:
    """The year and month a `.done` file's name gives."""
    year, month = _DONE_NAME.fullmatch(done.name).groups()
    return int(year), int(month)


def _check_no_month_missing(done_files: list[Path]) -> None:
    """F11: each year's fetched months run from its first to its last without a gap."""
    months_by_year: dict[int, set[int]] = {}
    for done in done_files:
        year, month = _done_month(done)
        months_by_year.setdefault(year, set()).add(month)
    for year, months in sorted(months_by_year.items()):
        first, last = min(months), max(months)
        missing = sorted(set(range(first, last + 1)) - months)
        if missing:
            raise SourceError(
                f"{', '.join(f'{year}-{month:02d}' for month in missing)} not fetched: the "
                f"extracted months of {year} run from {year}-{first:02d} to {year}-{last:02d} "
                f"without {', '.join(f'iw_{year}{month:02d}.done' for month in missing)} "
                f"(rule F11). Run python -m iceberg_forecast.fetch --years {year} --months "
                f"{first}-{last}, which fetches only the months without a .done file"
            )


def _zips_window(done: Path) -> Window:
    """The window the zips a `.done` file names span."""
    windows: list[Window] = []
    for name in done.read_text().split():
        match = _ZIP_WINDOW.fullmatch(name)
        if match is None:
            raise SourceError(f"{done.name}: {name!r} is not a mosaic zip name")
        start, end = (
            datetime.strptime(stamp, "%Y%m%d%H%M").replace(tzinfo=UTC) for stamp in match.groups()
        )
        windows.append(Window(start=start, end=end))
    if not windows:
        year, month = _done_month(done)
        raise SourceError(
            f"{year}-{month:02d}: {done.name} names no zip, so the month has no window (rule "
            f"F11). Delete it and run python -m iceberg_forecast.fetch --years {year} "
            f"--months {month}"
        )
    return Window(start=min(w.start for w in windows), end=max(w.end for w in windows))


def _read_parquet(path: Path, schema: pa.Schema) -> pd.DataFrame:
    """The file's columns of `schema`, in its order and types (rule F9 for the table)."""
    try:
        table = pq.read_table(path)
    except (OSError, pa.ArrowInvalid) as exc:
        raise SourceError(f"Cannot read {path.name}: {exc}") from exc
    for field in schema:
        if field.name not in table.column_names:
            raise SourceError(f"{path.name} has no {field.name} column")
        if not table.schema.field(field.name).type.equals(field.type):
            raise SourceError(
                f"{path.name}: column {field.name} is {table.schema.field(field.name).type}, "
                f"not {field.type}"
            )
    return table.select(schema.names).to_pandas()


def _union(polygons: pd.Series) -> shapely.Geometry:
    return polygons.iloc[0] if len(polygons) == 1 else shapely.union_all(polygons.to_numpy())
