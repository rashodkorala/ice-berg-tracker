"""Small land masks for tests, in the file format that app/data/land_mask.py reads."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapely

# A detection in the real 2026-04-25 mosaic (the fixture) that OpenStreetMap puts on a
# 0.2 km2 island in the Gulf of St. Lawrence. Copernicus gives it an area of 0.25 km2.
ISLAND_DETECTION = "NA-20260424-50.7546N-58.7565W"
ISLAND_LAT, ISLAND_LON = 50.754644885324595, -58.75651039698876


def square(lat: float, lon: float, half_side_deg: float = 0.003) -> shapely.Polygon:
    return shapely.box(
        lon - half_side_deg, lat - half_side_deg, lon + half_side_deg, lat + half_side_deg
    )


def write_mask(path: Path, polygons: list[shapely.Polygon]) -> Path:
    """A land mask holding `polygons`, covering latitudes 40 to 90."""
    info = {
        "format_version": 1,
        "lat_min": 40.0,
        "lat_max": 90.0,
        "source": "test polygons",
        "license": "test",
        "osm_data_date": "2026-12-12T21:00:00Z",
        "built_at": "2026-12-13T00:00:00Z",
    }
    tiles = []
    for polygon in polygons:
        centre = polygon.envelope.centroid
        tiles.append((math.floor(centre.y) + 90) * 360 + math.floor(centre.x) + 180)
    schema = pa.schema(
        [("tile", pa.int32()), ("geometry", pa.binary())],
        metadata={b"land_mask": json.dumps(info).encode()},
    )
    rows = sorted(zip(tiles, shapely.to_wkb(polygons).tolist(), strict=True))
    pq.write_table(
        pa.table({"tile": [t for t, _ in rows], "geometry": [g for _, g in rows]}, schema=schema),
        path,
    )
    return path
