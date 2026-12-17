"""The ocean the forecast covers, the grid of cells cut from it, and the ISO weeks the counts
are kept by.

The fetch extracts the box 43N to 61N, 66W to 45W, which leaves out Cape Farewell. The forecast
region is that box without two parts of it. The cells whose south edge is at or north of 57N and
whose west edge is at or east of 55W are south-west Greenland's coastal ice, which the owner put
out of scope. The cells whose west edge is at or west of 61W and whose south edge is at or south
of 49.5N are the Gulf of St. Lawrence west of Newfoundland and the Scotian Shelf, which bergs do
not reach.
"""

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


# The box the fetch extracts.
FETCH_BOX = Box(south=43.0, north=61.0, west=-66.0, east=-45.0)


# The grid: boxes 0.5 degrees of latitude by 1.0 degree of longitude, cut from FETCH_BOX and
# identified by their south-west corner. Both sizes are powers of two, so every corner is exact
# in binary floating point and serves as a key.
CELL_HEIGHT_DEG = 0.5
CELL_WIDTH_DEG = 1.0
GRID_ROWS = round((FETCH_BOX.north - FETCH_BOX.south) / CELL_HEIGHT_DEG)
GRID_COLS = round((FETCH_BOX.east - FETCH_BOX.west) / CELL_WIDTH_DEG)

# The parts of the fetch box out of the forecast region. Every edge of each lies on a cell edge,
# so every cell is wholly in a part or wholly out of it.
# South-west Greenland's coastal ice: the cells whose south edge is at or north of 57N and whose
# west edge is at or east of 55W.
GREENLAND_CORNER = Box(south=57.0, north=FETCH_BOX.north, west=-55.0, east=FETCH_BOX.east)
# The Gulf of St. Lawrence west of Newfoundland and the Scotian Shelf: the cells whose west edge
# is at or west of 61W and whose south edge is at or south of 49.5N, so the box of their points
# ends one cell further, at 60W and 50N.
GULF_AND_SCOTIAN_SHELF = Box(
    south=FETCH_BOX.south,
    north=49.5 + CELL_HEIGHT_DEG,
    west=FETCH_BOX.west,
    east=-61.0 + CELL_WIDTH_DEG,
)
LEFT_OUT = (GREENLAND_CORNER, GULF_AND_SCOTIAN_SHELF)


def cell_row(lat: npt.ArrayLike) -> npt.NDArray[np.int64]:
    """The grid row of each latitude in the box, 0 at its south edge."""
    return np.floor((np.asarray(lat) - FETCH_BOX.south) / CELL_HEIGHT_DEG).astype(np.int64)


def cell_col(lon: npt.ArrayLike) -> npt.NDArray[np.int64]:
    """The grid column of each longitude in the box, 0 at its west edge."""
    return np.floor((np.asarray(lon) - FETCH_BOX.west) / CELL_WIDTH_DEG).astype(np.int64)


def cell_south(row: npt.ArrayLike) -> npt.NDArray[np.float64]:
    return FETCH_BOX.south + np.asarray(row) * CELL_HEIGHT_DEG


def cell_west(col: npt.ArrayLike) -> npt.NDArray[np.float64]:
    return FETCH_BOX.west + np.asarray(col) * CELL_WIDTH_DEG


def in_region(lat: npt.ArrayLike, lon: npt.ArrayLike) -> npt.NDArray[np.bool_]:
    """Whether each point lies in the forecast region: in the box and in no part left out."""
    inside = FETCH_BOX.contains(lat, lon)
    for part in LEFT_OUT:
        inside = inside & ~part.contains(lat, lon)
    return inside


def _region_mask() -> npt.NDArray[np.bool_]:
    rows, cols = np.indices((GRID_ROWS, GRID_COLS))
    # A cell's south-west corner lies in a part left out exactly when the whole cell does.
    mask = in_region(cell_south(rows), cell_west(cols))
    mask.flags.writeable = False
    return mask


# Whether each cell of the grid, indexed (row, col), is in the forecast region.
REGION_MASK = _region_mask()
# The rows and columns of the region's cells, in row-major order.
REGION_ROWS, REGION_COLS = np.nonzero(REGION_MASK)


def cell_name(row: int, col: int) -> str:
    """The cell's south-west corner, such as `47.5N 52.0W`."""
    return f"{float(cell_south(row)):.1f}N {-float(cell_west(col)):.1f}W"


def cell_boxes(rows: npt.ArrayLike, cols: npt.ArrayLike) -> npt.NDArray[np.object_]:
    """The box of each given cell, as a polygon."""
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
