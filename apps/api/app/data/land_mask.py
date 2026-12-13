"""Which points lie on land, from OpenStreetMap land polygons.

Copernicus reports some islands and rocks as iceberg detections, so the seed drops every
detection whose point lies on land. `scripts/build_land_mask.py` builds the mask file from
OpenStreetMap's land polygons (https://osmdata.openstreetmap.de, ODbL).

The file is one Parquet table with a row per polygon:

- `tile` (int32): the 1-degree tile that holds the centre of the polygon's bounding box,
  numbered `(floor(lat) + 90) * 360 + floor(lon) + 180`.
- `geometry` (binary): the polygon as WKB, with OpenStreetMap's vertices unchanged.

Rows are sorted by tile, so reading a few tiles reads only the row groups that hold them.
Every bounding box is under 2 degrees on each side, so a polygon that touches a tile has its
centre in that tile or in one of its 8 neighbours: those 9 tiles hold all the land a point
in the middle one can lie on.

The file only answers for the latitudes it covers. A point outside them raises
`LandMaskError` instead of being called water.
"""
from __future__ import annotations

import os
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Literal, Self

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from numpy.typing import ArrayLike, NDArray
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

FORMAT_VERSION = 1
METADATA_KEY = b"land_mask"
# Kept below 2 so a polygon's centre tile is within one tile of every tile it touches.
MAX_POLYGON_DEGREES = 2.0
# Each row group holds about this many bytes of WKB. A reader reads whole row groups, and
# 1 MB groups kept a weekly scan's read to about a tenth of the file.
ROW_GROUP_BYTES = 1 << 20
WKB_BYTES_PER_VERTEX = 16

BUILD_COMMAND = "pnpm --filter api land-mask"


class LandMaskError(RuntimeError):
    """The land mask file is missing or unreadable, or cannot answer for a point."""


class LandMaskInfo(BaseModel):
    """What a land mask file covers and where its polygons came from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: Literal[1] = FORMAT_VERSION
    lat_min: float = Field(ge=-90, le=90)
    lat_max: float = Field(ge=-90, le=90)
    source: str
    license: str
    osm_data_date: str
    built_at: datetime

    @model_validator(mode="after")
    def _lat_range_is_ordered(self) -> Self:
        if self.lat_min >= self.lat_max:
            raise ValueError(f"lat_min {self.lat_min} is not below lat_max {self.lat_max}")
        return self


def write_land_mask(
    path: Path,
    polygons: NDArray[np.object_],
    info: LandMaskInfo,
    *,
    row_group_bytes: int = ROW_GROUP_BYTES,
) -> None:
    """Write `polygons` (shapely geometries) as a land mask file, replacing any file at `path`.

    The file is written next to `path` and renamed into place, so a reader never sees half
    a file. Raises `ValueError` if a polygon's bounding box is 2 degrees or more on a side.
    """
    polygons = np.asarray(polygons, dtype=object)
    bounds = shapely.bounds(polygons)
    too_big = np.flatnonzero(
        (bounds[:, 2] - bounds[:, 0] >= MAX_POLYGON_DEGREES)
        | (bounds[:, 3] - bounds[:, 1] >= MAX_POLYGON_DEGREES)
    )
    if too_big.size:
        raise ValueError(
            f"{too_big.size} polygons span {MAX_POLYGON_DEGREES} degrees or more, for example "
            f"one with bounds {bounds[too_big[0]].tolist()}; the tile lookup needs smaller ones."
        )

    tiles = _tile_keys((bounds[:, 1] + bounds[:, 3]) / 2, (bounds[:, 0] + bounds[:, 2]) / 2)
    order = np.argsort(tiles, kind="stable")
    tiles, polygons = tiles[order], polygons[order]

    schema = pa.schema(
        [("tile", pa.int32()), ("geometry", pa.binary())],
        metadata={METADATA_KEY: info.model_dump_json().encode()},
    )
    partial = path.with_name(f"{path.name}.partial")
    with pq.ParquetWriter(
        partial,
        schema,
        compression="zstd",
        # A quarter smaller than level 9 for 30 s more of a build that runs once per cache.
        compression_level=19,
        use_dictionary=["tile"],
        write_statistics=["tile"],
    ) as writer:
        for rows in _row_groups(shapely.get_num_coordinates(polygons), row_group_bytes):
            writer.write_table(
                pa.table(
                    {"tile": tiles[rows], "geometry": shapely.to_wkb(polygons[rows])},
                    schema=schema,
                )
            )
    os.replace(partial, path)


def _row_groups(vertices: NDArray[np.int64], row_group_bytes: int) -> list[slice]:
    """Consecutive row ranges holding about `row_group_bytes` of WKB each."""
    group = np.cumsum(vertices) * WKB_BYTES_PER_VERTEX // row_group_bytes
    starts = np.flatnonzero(np.diff(group, prepend=-1))
    return [slice(a, b) for a, b in pairwise(np.append(starts, len(vertices)))]


class LandMask:
    """A land mask file, read a few tiles at a time."""

    def __init__(self, path: Path, info: LandMaskInfo) -> None:
        self.path = path
        self.info = info

    @classmethod
    def open(cls, path: Path) -> LandMask:
        """Check that `path` is a land mask file; raises `LandMaskError` if it is not."""
        if not path.is_file():
            raise LandMaskError(
                f"No land mask at {path.resolve()}: build it with `{BUILD_COMMAND}` "
                "or point LAND_MASK_PATH at one."
            )
        try:
            metadata = pq.read_schema(path).metadata or {}
        except (OSError, pa.ArrowException) as exc:
            raise LandMaskError(f"{path.resolve()} is not a readable Parquet file: {exc}") from exc
        if METADATA_KEY not in metadata:
            raise LandMaskError(f"{path.resolve()} is not a land mask: it has no {METADATA_KEY!r}.")
        try:
            info = LandMaskInfo.model_validate_json(metadata[METADATA_KEY])
        except ValidationError as exc:
            raise LandMaskError(
                f"{path.resolve()} was built by an incompatible version; rebuild it with "
                f"`{BUILD_COMMAND}`: {exc}"
            ) from exc
        return cls(path, info)

    def on_land(self, lat: ArrayLike, lon: ArrayLike) -> NDArray[np.bool_]:
        """True for each point (degrees north and east) that lies on or inside a land polygon.

        Raises `LandMaskError` if any point is outside the mask's latitudes or not a
        longitude from -180 to 180: the mask cannot say whether it is water.
        """
        lat = np.asarray(lat, dtype=np.float64)
        lon = np.asarray(lon, dtype=np.float64)
        if lat.ndim != 1 or lat.shape != lon.shape:
            raise ValueError(f"lat {lat.shape} and lon {lon.shape} must be 1-D and the same length")
        self._check_covered(lat, lon)

        on_land = np.zeros(lat.shape, dtype=bool)
        if lat.size == 0:
            return on_land
        tree = shapely.STRtree(self._read_tiles(_tiles_around(lat, lon)))
        hits, _ = tree.query(shapely.points(lon, lat), predicate="intersects")
        on_land[hits] = True
        return on_land

    def _check_covered(self, lat: NDArray[np.float64], lon: NDArray[np.float64]) -> None:
        lat_min, lat_max = self.info.lat_min, self.info.lat_max
        covered = (lat >= lat_min) & (lat <= lat_max) & (lon >= -180) & (lon <= 180)
        if covered.all():
            return
        first = int(np.flatnonzero(~covered)[0])
        raise LandMaskError(
            f"{int((~covered).sum())} of {lat.size} points are outside the land mask, which "
            f"covers latitudes {lat_min} to {lat_max}, for example {lat[first]}, {lon[first]}; "
            "it cannot say whether they are on land."
        )

    def _read_tiles(self, tiles: NDArray[np.int32]) -> NDArray[np.object_]:
        """The polygons whose `tile` is in the sorted array `tiles`."""
        # Row groups are picked from their tile ranges here because pyarrow's own `in`
        # filter reads every row group once it is given more than about 50 tiles.
        file = pq.ParquetFile(self.path)
        tile_column = file.schema_arrow.get_field_index("tile")
        ranges = [
            file.metadata.row_group(i).column(tile_column).statistics
            for i in range(file.metadata.num_row_groups)
        ]
        first_tile = np.array([r.min for r in ranges])
        last_tile = np.array([r.max for r in ranges])
        holds_one = np.searchsorted(tiles, first_tile) < np.searchsorted(tiles, last_tile, "right")
        table = file.read_row_groups(
            np.flatnonzero(holds_one).tolist(), columns=["tile", "geometry"]
        )
        wanted = np.isin(table.column("tile").to_numpy(), tiles)
        return shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False)[wanted])


def _tiles_around(lat: NDArray[np.float64], lon: NDArray[np.float64]) -> NDArray[np.int32]:
    """Sorted keys of each point's tile and its 8 neighbours."""
    rows, cols = np.divmod(np.unique(_tile_keys(lat, lon)), 360)
    row_steps, col_steps = (steps.ravel() for steps in np.meshgrid([-1, 0, 1], [-1, 0, 1]))
    rows = (rows[:, None] + row_steps).ravel()
    cols = (cols[:, None] + col_steps).ravel()
    exists = (rows >= 0) & (rows < 180) & (cols >= 0) & (cols < 360)
    return np.unique(rows[exists] * 360 + cols[exists])


def _tile_keys(lat: NDArray[np.float64], lon: NDArray[np.float64]) -> NDArray[np.int32]:
    # Latitude 90 and longitude 180 are the far edges of the last tiles, not new tiles.
    rows = np.clip(np.floor(lat).astype(np.int32) + 90, 0, 179)
    cols = np.clip(np.floor(lon).astype(np.int32) + 180, 0, 359)
    return rows * 360 + cols
