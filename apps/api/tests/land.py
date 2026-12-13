"""Small land masks for tests, written by the same code as the real one."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import shapely

from app.data.land_mask import ROW_GROUP_BYTES, LandMaskInfo, write_land_mask

# A detection in the real 2026-04-25 mosaic (the fixture) that OpenStreetMap puts on a
# 0.2 km2 island in the Gulf of St. Lawrence. Copernicus gives it an area of 0.25 km2.
ISLAND_DETECTION = "NA-20260424-50.7546N-58.7565W"
ISLAND_LAT, ISLAND_LON = 50.754644885324595, -58.75651039698876


def square(lat: float, lon: float, half_side_deg: float = 0.003) -> shapely.Polygon:
    return shapely.box(
        lon - half_side_deg, lat - half_side_deg, lon + half_side_deg, lat + half_side_deg
    )


def write_mask(
    path: Path,
    polygons: list[shapely.Polygon],
    *,
    lat_min: float = 40.0,
    lat_max: float = 90.0,
    row_group_bytes: int = ROW_GROUP_BYTES,
) -> Path:
    info = LandMaskInfo(
        lat_min=lat_min,
        lat_max=lat_max,
        source="test polygons",
        license="test",
        osm_data_date="2026-12-12T21:00:00Z",
        built_at=datetime(2026, 12, 13, tzinfo=UTC),
    )
    write_land_mask(path, np.array(polygons, dtype=object), info, row_group_bytes=row_group_bytes)
    return path
