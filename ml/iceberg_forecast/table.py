"""Turn the extracted months into the cell-week table of the forecast region.

Each row says how often one cell was imaged in one week and how many bergs it held.

    uv run python -m iceberg_forecast.table

Writes `table/cell_weeks_all_detections.parquet`, `table/cell_weeks_no_ice_edge.parquet`
(the same with detections 10 km or less from the ice edge dropped) and `table/summary.json`
under `ml/data/forecast/`.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from iceberg_forecast import cleaning
from iceberg_forecast.coverage import SIMPLIFY_TOLERANCE_DEG, pass_looks, pass_starts
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.region import (
    FETCH_BOX,
    LEFT_OUT,
    REGION_COLS,
    REGION_MASK,
    REGION_ROWS,
    Week,
    cell_col,
    cell_name,
    cell_row,
    cell_south,
    cell_west,
    in_region,
    week_keys,
)
from iceberg_forecast.sources import (
    FIXED_TARGETS_PATH,
    FixedTarget,
    SourceError,
    Window,
    read_extracts,
    read_fixed_targets,
)
from iceberg_forecast.years import DETECTOR_CHANGE, KNOWN_YEARS

logger = logging.getLogger(__name__)

# `rate` is null below this many looks: the cell was not imaged, which never means no bergs.
MIN_LOOKS = 0.5
# F10: no year's window starts before 1 February 00:00 UTC.
SEASON_START_MONTH = 2


class Variant(StrEnum):
    ALL_DETECTIONS = "all_detections"
    NO_ICE_EDGE = "no_ice_edge"


class Dropped(StrEnum):
    """Why a detection is not counted, by the first rule that drops it."""

    # In the fetch box but in a part of it the forecast region leaves out.
    OUTSIDE_REGION = "outside_region"
    NO_FRAME = "no_frame"
    SHIP = "F1_ship"
    FIXED_TARGET = "F4_fixed_target"
    SAME_BERG = "F2_same_berg"
    FIXED_SPOT = "F3_fixed_spot"


TABLE_SCHEMA = pa.schema(
    [
        ("cell", pa.string()),
        # The cell's south-west corner, in degrees.
        ("cell_lat", pa.float64()),
        ("cell_lon", pa.float64()),
        ("iso_year", pa.int64()),
        ("iso_week", pa.int64()),
        ("looks", pa.float64()),
        ("dots", pa.int64()),
        ("rate", pa.float64()),
        # Over the counted detections in the cell that week; null when there are none.
        ("icedist_median_km", pa.float64()),
        ("ice_edge_share", pa.float64()),
    ]
)


@dataclass(frozen=True)
class CleanDetections:
    """Every detection with its pass, week and cell, and why it is not counted, if it is not."""

    # The extract's detection columns plus `pass_start`, `iso_year`, `iso_week`, `row`,
    # `col` and `dropped` (a Dropped value, or null when the detection counts).
    detections: pd.DataFrame
    fixed_spots: int


@dataclass(frozen=True)
class TableInputs:
    """What the cell-week tables are summed from."""

    weeks: list[Week]
    windows: dict[int, Window]
    # The frames of the passes of used weeks: `frame_time`, `geometry` and `pass_start`.
    frames: pd.DataFrame
    # Each of those passes' look at each cell of the forecast region, as pass_looks gives it.
    looks: pd.DataFrame
    clean: CleanDetections

    def counted(self, variant: Variant) -> pd.DataFrame:
        """The detections the variant's table counts: kept by the rules and in a used week."""
        counted = counted_detections(self.clean, variant)
        return counted[_in_weeks(counted, self.weeks)]


def used_weeks(windows: Mapping[int, Window]) -> list[Week]:
    """F10: the weeks whose seven days all lie inside their year's fetched window, which starts
    no earlier than 1 February 00:00 UTC."""
    weeks: list[Week] = []
    for year, window in sorted(windows.items()):
        start = max(window.start, datetime(year, SEASON_START_MONTH, 1, tzinfo=UTC))
        week = Week.of(start)
        if week.start < start:
            week = week.plus(1)
        while week.end <= window.end:
            weeks.append(week)
            week = week.plus(1)
    return weeks


def clean_detections(
    detections: pd.DataFrame,
    frames: pd.DataFrame,
    fixed_targets: Sequence[FixedTarget],
    spot_years: Collection[int],
) -> CleanDetections:
    """Drop detections outside the forecast region and those without a frame, then apply F1,
    F4, F2 and F3 in that order, each to what the ones before it kept.

    `frames` has `frame_time` and `pass_start`. A detection whose time matches no frame has no
    pass and no look, so it is not counted. Fixed spots (F3) are found among the kept
    detections of `spot_years` only, so a year left out of them cannot change which
    detections of the others are dropped (rule F7), and are dropped in every year.
    """
    frame_pass = pd.Series(frames["pass_start"].to_numpy(), index=frames["frame_time"])
    out = detections.copy()
    out["pass_start"] = out["observed_at"].map(frame_pass)
    # A detection without a frame is kept by the week it was imaged in, for the report.
    out = out.join(week_keys(out["pass_start"].fillna(out["observed_at"])))
    out["row"] = cell_row(out["lat"])
    out["col"] = cell_col(out["lon"])
    out["dropped"] = pd.Series(pd.NA, index=out.index, dtype="string")

    def drop(
        rule: Dropped, keep: Callable[[pd.DataFrame], pd.Series | npt.NDArray[np.bool_]]
    ) -> pd.DataFrame:
        counted = out[out["dropped"].isna()]
        out.loc[counted.index[~keep(counted)], "dropped"] = rule
        return out[out["dropped"].isna()]

    drop(Dropped.OUTSIDE_REGION, lambda kept: in_region(kept["lat"], kept["lon"]))
    drop(Dropped.NO_FRAME, lambda kept: kept["pass_start"].notna())
    drop(Dropped.SHIP, cleaning.keep_not_ships)
    drop(
        Dropped.FIXED_TARGET, partial(cleaning.keep_away_from_fixed_targets, targets=fixed_targets)
    )
    counted = drop(Dropped.SAME_BERG, cleaning.keep_one_per_berg)
    spots = cleaning.find_fixed_spots(counted[counted["observed_at"].dt.year.isin(spot_years)])
    drop(Dropped.FIXED_SPOT, partial(cleaning.keep_away_from_fixed_spots, spot_centres=spots))
    return CleanDetections(detections=out, fixed_spots=len(spots))


def counted_detections(clean: CleanDetections, variant: Variant) -> pd.DataFrame:
    """The detections a variant counts."""
    counted = clean.detections[clean.detections["dropped"].isna()]
    if variant is Variant.NO_ICE_EDGE:
        counted = counted[cleaning.keep_off_ice_edge(counted)]
    return counted


def cell_week_table(
    counted: pd.DataFrame, looks: pd.DataFrame, weeks: Sequence[Week]
) -> pd.DataFrame:
    """One row per cell of the forecast region and used week, in TABLE_SCHEMA.

    `counted` holds the counted detections with `iso_year`, `iso_week`, `row`, `col`; `looks`
    holds each pass's look at each cell with `pass_start`, `row`, `col`, `look`.
    """
    key = ["iso_year", "iso_week", "row", "col"]
    grid = pd.MultiIndex.from_tuples(
        [
            (week.iso_year, week.iso_week, row, col)
            for week in weeks
            for row, col in zip(REGION_ROWS.tolist(), REGION_COLS.tolist(), strict=True)
        ],
        names=key,
    )
    pass_weeks = week_keys(looks["pass_start"])
    looks_by_cell = (
        pd.concat([pass_weeks, looks[["row", "col", "look"]]], axis=1).groupby(key)["look"].sum()
    )
    near_edge = (counted["icedist_km"] <= cleaning.ICE_EDGE_KM).where(counted["icedist_km"].notna())
    by_cell = (
        counted.assign(near_edge=near_edge.astype("float64"))
        .groupby(key)
        .agg(
            dots=("observed_at", "size"),
            icedist_median_km=("icedist_km", "median"),
            ice_edge_share=("near_edge", "mean"),
        )
    )
    table = pd.DataFrame(index=grid).join(looks_by_cell.rename("looks")).join(by_cell)
    table = table.reset_index()
    table["looks"] = table["looks"].fillna(0.0)
    table["dots"] = table["dots"].fillna(0).astype(np.int64)
    table["rate"] = rate_of(table["dots"], table["looks"])
    table["cell"] = [cell_name(r, c) for r, c in zip(table["row"], table["col"], strict=True)]
    table["cell_lat"] = cell_south(table["row"])
    table["cell_lon"] = cell_west(table["col"])
    return table[TABLE_SCHEMA.names]


def rate_of(dots: pd.Series, looks: pd.Series) -> pd.Series:
    """`dots / looks`, the bergs seen per full look, null below MIN_LOOKS."""
    return (dots / looks).where(looks >= MIN_LOOKS)


def table_path(out_dir: Path, variant: Variant) -> Path:
    return out_dir / "table" / f"cell_weeks_{variant}.parquet"


def read_table(path: Path, last_year: int | None = None) -> pd.DataFrame:
    """The cell-week table, checked where it enters: the columns of TABLE_SCHEMA and only
    cells of the forecast region, which a table built before a part of the box was cut does
    not have. With `last_year`, the rows of later years are filtered out as the file is read,
    so they never reach memory."""
    later_years_out = None if last_year is None else [("iso_year", "<=", last_year)]
    try:
        table = pq.read_table(path, filters=later_years_out)
    except OSError as exc:
        raise SystemExit(
            f"Cannot read {path}: {exc}. Run python -m iceberg_forecast.table first"
        ) from exc
    missing = [name for name in TABLE_SCHEMA.names if name not in table.column_names]
    if missing:
        raise SystemExit(f"{path} has no {', '.join(missing)} column")
    rows = table.select(TABLE_SCHEMA.names).cast(TABLE_SCHEMA).to_pandas()
    outside = ~in_region(rows["cell_lat"], rows["cell_lon"])
    if outside.any():
        raise SystemExit(
            f"{path} has {int(outside.sum())} rows of cells outside the forecast region. "
            "Run python -m iceberg_forecast.table again"
        )
    return rows


def era(window: Window) -> str:
    """Whether a year's window lies before or after the November 2023 detector change."""
    if window.end <= DETECTOR_CHANGE:
        return "before_detector_change"
    if window.start >= DETECTOR_CHANGE:
        return "after_detector_change"
    return "spans_detector_change"


def year_summary(
    table: pd.DataFrame,
    clean: CleanDetections,
    counted: pd.DataFrame,
    weeks: Sequence[Week],
    windows: Mapping[int, Window],
) -> dict[int, dict[str, Any]]:
    """Per year, over the forecast region only: the numbers that show how far one year's counts
    compare with another's."""
    # Detections outside the region are labelled before any rule runs, so every other one lies
    # in the region.
    in_region = ~clean.detections["dropped"].eq(Dropped.OUTSIDE_REGION).fillna(False)
    in_region_weeks = in_region & _in_weeks(clean.detections, weeks)
    summary: dict[int, dict[str, Any]] = {}
    for year, rows in table.groupby("iso_year"):
        year_detections = clean.detections[in_region_weeks & (clean.detections["iso_year"] == year)]
        year_counted = counted[_in_weeks(counted, weeks) & (counted["iso_year"] == year)]
        dropped = year_detections["dropped"].value_counts()
        looks_by_week = rows.groupby("iso_week")["looks"].sum()
        summary[int(year)] = {
            "era": era(windows[int(year)]),
            "weeks_used": int(rows["iso_week"].nunique()),
            "weeks_with_any_look": int((looks_by_week > 0).sum()),
            "first_week": str(Week(int(year), int(rows["iso_week"].min()))),
            "last_week": str(Week(int(year), int(rows["iso_week"].max()))),
            "total_looks": round(float(rows["looks"].sum()), 3),
            "total_dots": int(rows["dots"].sum()),
            "mean_rate": _rounded(rows["rate"].mean()),
            "cell_weeks_imaged": int(rows["rate"].notna().sum()),
            "median_length_m": _rounded(year_counted["length_m"].median()),
            "null_ais_km_share": _rounded(year_detections["ais_km"].isna().mean()),
            "null_icedist_km_share": _rounded(year_detections["icedist_km"].isna().mean()),
            "counted_dots_share_by_sat": _shares(year_counted["sat"]),
            "detections_in_used_weeks": len(year_detections),
            "dropped": {
                rule.value: int(dropped.get(rule.value, 0))
                for rule in Dropped
                if rule is not Dropped.OUTSIDE_REGION
            },
            "dropped_near_ice_edge": len(year_detections) - int(dropped.sum()) - len(year_counted),
        }
    return summary


def _in_weeks(detections: pd.DataFrame, weeks: Sequence[Week]) -> pd.Series:
    keys = pd.MultiIndex.from_arrays([detections["iso_year"], detections["iso_week"]])
    return pd.Series(
        keys.isin([(week.iso_year, week.iso_week) for week in weeks]), index=detections.index
    )


def _rounded(value: float) -> float | None:
    return None if pd.isna(value) else round(float(value), 4)


def _shares(values: pd.Series) -> dict[str, float]:
    """Each value's share of `values`, a null value counted as `null`."""
    shares = values.fillna("null").value_counts(normalize=True).sort_index()
    return {str(value): round(float(share), 4) for value, share in shares.items()}


def read_inputs(out_dir: Path, fixed_targets_path: Path) -> TableInputs:
    """The extracted months under `out_dir`, cleaned, and the passes of used weeks with their
    looks."""
    started = time.monotonic()
    extracts = read_extracts(out_dir / "extracted", SIMPLIFY_TOLERANCE_DEG)
    logger.info(
        "read %d detections and %d frames in %.0f s",
        len(extracts.detections),
        len(extracts.frames),
        time.monotonic() - started,
    )
    weeks = used_weeks(extracts.windows)
    frames = extracts.frames.assign(pass_start=pass_starts(extracts.frames["frame_time"]))
    pass_week = week_keys(frames["pass_start"])
    in_used_week = pd.MultiIndex.from_frame(pass_week).isin(
        [(week.iso_year, week.iso_week) for week in weeks]
    )
    looks = pass_looks(frames[in_used_week])
    logger.info(
        "%d used weeks, %d passes, coverage in %.0f s",
        len(weeks),
        frames.loc[in_used_week, "pass_start"].nunique(),
        time.monotonic() - started,
    )

    clean = clean_detections(
        extracts.detections, frames, read_fixed_targets(fixed_targets_path), KNOWN_YEARS
    )
    logger.info(
        "%d of %d detections lie in the parts of the fetch box left out of the forecast region",
        int((clean.detections["dropped"] == Dropped.OUTSIDE_REGION).sum()),
        len(clean.detections),
    )
    return TableInputs(
        weeks=weeks,
        windows=extracts.windows,
        frames=frames[in_used_week],
        looks=looks,
        clean=clean,
    )


def build(out_dir: Path, fixed_targets_path: Path) -> None:
    started = time.monotonic()
    inputs = read_inputs(out_dir, fixed_targets_path)
    table_dir = out_dir / "table"
    table_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "windows": {
            str(year): {"start": window.start.isoformat(), "end": window.end.isoformat()}
            for year, window in sorted(inputs.windows.items())
        },
        "region": {
            "fetch_box": asdict(FETCH_BOX),
            "left_out": [asdict(part) for part in LEFT_OUT],
            "cells": int(REGION_MASK.sum()),
            "cells_left_out": int(REGION_MASK.size - REGION_MASK.sum()),
        },
        "detector_change": DETECTOR_CHANGE.isoformat(),
        "fixed_spots": inputs.clean.fixed_spots,
        "spot_years": list(KNOWN_YEARS),
        "simplify_tolerance_deg": SIMPLIFY_TOLERANCE_DEG,
        "variants": {},
    }
    for variant in Variant:
        counted = inputs.counted(variant)
        table = cell_week_table(counted, inputs.looks, inputs.weeks)
        pq.write_table(
            pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False),
            table_path(out_dir, variant),
        )
        summary["variants"][variant.value] = {
            "rows": len(table),
            "per_year": year_summary(table, inputs.clean, counted, inputs.weeks, inputs.windows),
        }
        logger.info(
            "%s: %d rows, %d with a rate, %d dots",
            variant,
            len(table),
            int(table["rate"].notna().sum()),
            int(table["dots"].sum()),
        )
    (table_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    logger.info("table written to %s in %.0f s", table_dir, time.monotonic() - started)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="default: ml/data/forecast")
    parser.add_argument(
        "--fixed-targets",
        type=Path,
        default=FIXED_TARGETS_PATH,
        help="default: apps/api/app/data/fixed_targets.json",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        build(args.out, args.fixed_targets)
    except SourceError as exc:
        raise SystemExit(f"table stopped: {exc}") from exc


if __name__ == "__main__":
    main()
