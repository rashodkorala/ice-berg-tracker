"""The ocean the forecast covers, 43N to 61N, 66W to 45W, which leaves out Cape Farewell, the
grid of cells cut from it, and the ISO weeks the counts are kept by."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import numpy.typing as npt
import pandas as pd
import shapely


@dataclass(frozen=True)
class Box:
    """A latitude-longitude box in degrees, west longitudes negative."""

    south: float
    north: float
    west: float
    east: float

    def contains(self, lat: npt.ArrayLike, lon: npt.ArrayLike) -> npt.NDArray[np.bool_]:
        """Whether each point lies in the box.

        The south and west edges are inside and the north and east edges are not, so a grid
        of boxes cut from this one puts every point in exactly one box.
        """
        lat, lon = np.asarray(lat), np.asarray(lon)
        return (lat >= self.south) & (lat < self.north) & (lon >= self.west) & (lon < self.east)

    @property
    def polygon(self) -> shapely.Polygon:
        return shapely.box(self.west, self.south, self.east, self.north)


REGION = Box(south=43.0, north=61.0, west=-66.0, east=-45.0)


# The forecast's grid: boxes 0.5 degrees of latitude by 1.0 degree of longitude, cut from
# REGION and identified by their south-west corner. Both sizes are powers of two, so every
# corner is exact in binary floating point and serves as a key.
CELL_HEIGHT_DEG = 0.5
CELL_WIDTH_DEG = 1.0
GRID_ROWS = round((REGION.north - REGION.south) / CELL_HEIGHT_DEG)
GRID_COLS = round((REGION.east - REGION.west) / CELL_WIDTH_DEG)


def cell_row(lat: npt.ArrayLike) -> npt.NDArray[np.int64]:
    """The grid row of each latitude in the region, 0 at its south edge."""
    return np.floor((np.asarray(lat) - REGION.south) / CELL_HEIGHT_DEG).astype(np.int64)


def cell_col(lon: npt.ArrayLike) -> npt.NDArray[np.int64]:
    """The grid column of each longitude in the region, 0 at its west edge."""
    return np.floor((np.asarray(lon) - REGION.west) / CELL_WIDTH_DEG).astype(np.int64)


def cell_south(row: npt.ArrayLike) -> npt.NDArray[np.float64]:
    return REGION.south + np.asarray(row) * CELL_HEIGHT_DEG


def cell_west(col: npt.ArrayLike) -> npt.NDArray[np.float64]:
    return REGION.west + np.asarray(col) * CELL_WIDTH_DEG


def cell_name(row: int, col: int) -> str:
    """The cell's south-west corner, such as `47.5N 52.0W`."""
    return f"{float(cell_south(row)):.1f}N {-float(cell_west(col)):.1f}W"


def cell_boxes() -> npt.NDArray[np.object_]:
    """Every cell's box as a polygon, in row-major order: cell (row, col) is at
    `row * GRID_COLS + col`."""
    rows, cols = np.divmod(np.arange(GRID_ROWS * GRID_COLS), GRID_COLS)
    south, west = cell_south(rows), cell_west(cols)
    return shapely.box(west, south, west + CELL_WIDTH_DEG, south + CELL_HEIGHT_DEG)


@dataclass(frozen=True, order=True)
class Week:
    """An ISO week, Monday 00:00 UTC to the next Monday 00:00 UTC."""

    iso_year: int
    iso_week: int

    @classmethod
    def of(cls, moment: datetime) -> Week:
        iso = moment.astimezone(UTC).isocalendar()
        return cls(iso.year, iso.week)

    @property
    def start(self) -> datetime:
        return datetime.combine(
            date.fromisocalendar(self.iso_year, self.iso_week, 1), time(), tzinfo=UTC
        )

    @property
    def end(self) -> datetime:
        return self.start + timedelta(days=7)

    @property
    def thursday(self) -> date:
        """The day that names the week's month, as it names the ISO year."""
        return date.fromisocalendar(self.iso_year, self.iso_week, 4)

    def plus(self, weeks: int) -> Week:
        return Week.of(self.start + timedelta(weeks=weeks))

    def __str__(self) -> str:
        return f"{self.iso_year}-W{self.iso_week:02d}"


def week_keys(moments: pd.Series) -> pd.DataFrame:
    """The ISO week of each UTC moment, as `iso_year` and `iso_week` columns."""
    iso = moments.dt.isocalendar()
    return pd.DataFrame(
        {"iso_year": iso["year"].astype(np.int64), "iso_week": iso["week"].astype(np.int64)},
        index=moments.index,
    )
