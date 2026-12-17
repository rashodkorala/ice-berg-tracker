"""The features and label of each cell and week (rules F6, F7, F9).

The row of cell `c` and week `t` has features from weeks up to and including `t` of its own
year, and a climatology from other years; its label is the cell's `rate` in week `t + 1`.

Each year is held as arrays over the whole grid, where a cell that was not imaged, a cell of a
part left out of the forecast region and a cell off the grid all read as NaN. A mean over cells,
of neighbours or of the region, is the mean over the cells that read a rate; so a cell next to
a part left out averages its neighbours in the region, as a cell on the box edge averages those
on the grid, and the feature is NaN when none of them was imaged. Rows exist only for the cells
of the forecast region.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

from iceberg_forecast.region import (
    GRID_COLS,
    GRID_ROWS,
    REGION_COLS,
    REGION_ROWS,
    cell_col,
    cell_name,
    cell_row,
    cell_south,
    cell_west,
)

type Cube = npt.NDArray[np.float64]

# The features of a row, in the model's column order.
BASE_FEATURES = (
    "rate",
    "rate_lag1",
    "rate_lag2",
    "looks",
    "neighbours_rate",
    "north_rate",
    "north_rate_lag1",
    "south_rate",
    "region_rate",
    "season_region_rate",
    "iso_week",
    "cell_lat",
    "cell_lon",
    "climatology_rate",
)
# Rule F9: left out of every year when any year has no icedist_km at all.
ICEDIST_FEATURES = ("icedist_median_km", "ice_edge_share")
# The weeks a climatology covers, counted from the row's week: t, t + 1 and t + 2.
CLIMATOLOGY_WEEKS = (0, 1, 2)

NEIGHBOURS = tuple((dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0))
# Rows grow northward, so the cells north of a cell are one row up.
NORTH = ((1, -1), (1, 0), (1, 1))
SOUTH = ((-1, -1), (-1, 0), (-1, 1))


@dataclass(frozen=True)
class YearRates:
    """One year's rates as an array indexed (week, row, col), week 0 being `first_week`: all a
    climatology needs of a year."""

    year: int
    first_week: int
    rate: Cube

    @property
    def weeks(self) -> npt.NDArray[np.int64]:
        return self.first_week + np.arange(self.rate.shape[0])


@dataclass(frozen=True)
class YearCubes(YearRates):
    """One year of the table as arrays indexed (week, row, col), week 0 being `first_week`."""

    looks: Cube
    icedist_median_km: Cube
    ice_edge_share: Cube

    def rates(self) -> YearRates:
        return YearRates(year=self.year, first_week=self.first_week, rate=self.rate)


def cubes_by_year(table: pd.DataFrame) -> dict[int, YearCubes]:
    """The table, which holds every cell of the forecast region in every used week, as arrays
    per year."""
    cubes: dict[int, YearCubes] = {}
    for year, rows in table.groupby("iso_year"):
        first, last = int(rows["iso_week"].min()), int(rows["iso_week"].max())
        index = (
            rows["iso_week"].to_numpy() - first,
            cell_row(rows["cell_lat"].to_numpy()),
            cell_col(rows["cell_lon"].to_numpy()),
        )
        weeks = last - first + 1
        cubes[int(year)] = YearCubes(
            year=int(year),
            first_week=first,
            **{
                column: _filled(weeks, index, rows[column])
                for column in ("rate", "looks", "icedist_median_km", "ice_edge_share")
            },
        )
    return cubes


def _filled(weeks: int, index: tuple[npt.NDArray[np.int64], ...], values: pd.Series) -> Cube:
    cube = np.full((weeks, GRID_ROWS, GRID_COLS), np.nan)
    cube[index] = values.to_numpy(dtype=np.float64, na_value=np.nan)
    return cube


def icedist_available(table: pd.DataFrame) -> bool:
    """F9: whether every year has an `icedist_km` value on some cell it counted bergs in."""
    counted = table[table["dots"] > 0]
    has_value = counted["icedist_median_km"].notna().groupby(counted["iso_year"]).any()
    years = table["iso_year"].unique()
    return bool(has_value.reindex(years, fill_value=False).all())


def feature_names(with_icedist: bool) -> list[str]:
    return [*BASE_FEATURES, *(ICEDIST_FEATURES if with_icedist else ())]


def feature_rows(
    cubes: dict[int, YearCubes], years: Collection[int], climatology_years: Collection[int]
) -> pd.DataFrame:
    """One row per cell of the forecast region and week of `years`, with every feature,
    `label` (the rate in week `t + 1`, null when that week is not imaged or not in the table)
    and `label_looks`.

    The climatology of a row comes from `climatology_years` other than the row's own year
    (rule F7). Rows with a null label are kept, for the forecast of the week after the table.
    """
    parts: list[pd.DataFrame] = []
    for year in sorted(years):
        cube = cubes[year]
        others = [cubes[y] for y in sorted(climatology_years) if y != year and y in cubes]
        by_cell = {
            "rate": cube.rate,
            "rate_lag1": _earlier(cube.rate, 1),
            "rate_lag2": _earlier(cube.rate, 2),
            "looks": cube.looks,
            "neighbours_rate": _mean_of_cells(cube.rate, NEIGHBOURS),
            "north_rate": _mean_of_cells(cube.rate, NORTH),
            "north_rate_lag1": _earlier(_mean_of_cells(cube.rate, NORTH), 1),
            "south_rate": _mean_of_cells(cube.rate, SOUTH),
            "region_rate": _region_mean(cube.rate),
            "season_region_rate": _season_mean(cube.rate),
            "climatology_rate": climatology(cube, others),
            "icedist_median_km": cube.icedist_median_km,
            "ice_edge_share": cube.ice_edge_share,
            "label": _later(cube.rate, 1),
            "label_looks": _later(cube.looks, 1),
        }
        weeks, cells = len(cube.weeks), len(REGION_ROWS)
        parts.append(
            pd.DataFrame(
                {
                    "iso_year": np.full(weeks * cells, year),
                    "iso_week": np.repeat(cube.weeks, cells),
                    "row": np.tile(REGION_ROWS, weeks),
                    "col": np.tile(REGION_COLS, weeks),
                    # Each cube read at the region's cells, week by week.
                    **{
                        name: values[:, REGION_ROWS, REGION_COLS].ravel()
                        for name, values in by_cell.items()
                    },
                }
            )
        )
    frame = pd.concat(parts, ignore_index=True)
    frame["cell"] = [cell_name(r, c) for r, c in zip(frame["row"], frame["col"], strict=True)]
    frame["cell_lat"] = cell_south(frame["row"].to_numpy())
    frame["cell_lon"] = cell_west(frame["col"].to_numpy())
    return frame


def climatology(cube: YearRates, others: Sequence[YearRates]) -> Cube:
    """The mean rate of each cell in weeks t, t + 1 and t + 2 of the `others` years, for each
    week t of the cube."""
    return cell_climatology(cube.weeks, others)


def cell_climatology(weeks: npt.NDArray[np.int64], others: Sequence[YearRates]) -> Cube:
    """Per week t of `weeks`, the mean rate of each cell in weeks t, t + 1 and t + 2 of the
    `others` years, pooled over every imaged cell-week; NaN where none of them imaged the
    cell."""
    total = np.zeros((len(weeks), GRID_ROWS, GRID_COLS))
    count = np.zeros((len(weeks), GRID_ROWS, GRID_COLS))
    for other in others:
        for offset in CLIMATOLOGY_WEEKS:
            values = _weeks_of(other, weeks + offset)
            total += np.nan_to_num(values)
            count += ~np.isnan(values)
    return _divide(total, count)


def region_climatology(
    weeks: npt.NDArray[np.int64], others: Sequence[YearRates]
) -> npt.NDArray[np.float64]:
    """Per week `t` of `weeks`, the mean rate over every cell in weeks t, t + 1 and t + 2 of the
    `others`."""
    total = np.zeros(len(weeks))
    count = np.zeros(len(weeks))
    for other in others:
        for offset in CLIMATOLOGY_WEEKS:
            values = _weeks_of(other, weeks + offset)
            total += np.nansum(values, axis=(1, 2))
            count += (~np.isnan(values)).sum(axis=(1, 2))
    return _divide(total, count)


def climatology_forecast(
    rows: pd.DataFrame, others: Sequence[YearRates]
) -> npt.NDArray[np.float64]:
    """The climatology baseline of each row, from the `others` years alone: the cell's mean rate
    in weeks t, t + 1 and t + 2 of them, and where none of them imaged the cell in those weeks,
    the region's mean rate in them."""
    weeks = np.unique(rows["iso_week"].to_numpy())
    at = np.searchsorted(weeks, rows["iso_week"].to_numpy())
    rows_at = cell_row(rows["cell_lat"].to_numpy())
    cols_at = cell_col(rows["cell_lon"].to_numpy())
    by_cell = cell_climatology(weeks, others)[at, rows_at, cols_at]
    return np.where(np.isnan(by_cell), region_climatology(weeks, others)[at], by_cell)


def _weeks_of(cube: YearRates, weeks: npt.NDArray[np.int64]) -> Cube:
    """The cube's rates at the given ISO weeks, NaN for weeks it does not have."""
    index = weeks - cube.first_week
    present = (index >= 0) & (index < cube.rate.shape[0])
    values = np.full((len(weeks), GRID_ROWS, GRID_COLS), np.nan)
    values[present] = cube.rate[index[present]]
    return values


def _earlier(values: Cube, weeks: int) -> Cube:
    """Each week's value `weeks` weeks before, NaN before the first week."""
    shifted = np.full_like(values, np.nan)
    shifted[weeks:] = values[:-weeks]
    return shifted


def _later(values: Cube, weeks: int) -> Cube:
    shifted = np.full_like(values, np.nan)
    shifted[:-weeks] = values[weeks:]
    return shifted


def _mean_of_cells(values: Cube, offsets: tuple[tuple[int, int], ...]) -> Cube:
    """The mean over the imaged cells at the given (row, col) offsets; NaN when none is."""
    total = np.zeros_like(values)
    count = np.zeros_like(values)
    for dr, dc in offsets:
        shifted = _cell_at(values, dr, dc)
        total += np.nan_to_num(shifted)
        count += ~np.isnan(shifted)
    return _divide(total, count)


def _cell_at(values: Cube, dr: int, dc: int) -> Cube:
    """At each cell, the value of the cell `dr` rows and `dc` columns away, NaN off the grid."""
    shifted = np.full_like(values, np.nan)
    rows, cols = values.shape[1], values.shape[2]
    target_rows = slice(max(0, -dr), rows - max(0, dr))
    target_cols = slice(max(0, -dc), cols - max(0, dc))
    source_rows = slice(max(0, dr), rows - max(0, -dr))
    source_cols = slice(max(0, dc), cols - max(0, -dc))
    shifted[:, target_rows, target_cols] = values[:, source_rows, source_cols]
    return shifted


def _region_mean(values: Cube) -> Cube:
    total = np.nansum(values, axis=(1, 2), keepdims=True)
    count = (~np.isnan(values)).sum(axis=(1, 2), keepdims=True)
    return np.broadcast_to(_divide(total, count), values.shape)


def _season_mean(values: Cube) -> Cube:
    """The mean over every imaged cell-week of the year up to and including each week."""
    total = np.cumsum(np.nansum(values, axis=(1, 2)))
    count = np.cumsum((~np.isnan(values)).sum(axis=(1, 2)))
    return np.broadcast_to(_divide(total, count)[:, None, None], values.shape)


def _divide(
    total: npt.NDArray[np.float64], count: npt.NDArray[np.float64]
) -> npt.NDArray[np.float64]:
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan)
