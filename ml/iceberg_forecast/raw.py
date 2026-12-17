"""Read Copernicus Sentinel-1 IW mosaic zips into the region's detections and radar frames.

Each zip holds a point shapefile of detections, `iceberg_point_iw_mosaic_<window>`, and a
`satcov_poly_iw_mosaic_<window>` shapefile with one or more polygons per radar frame. A
detection's `RECDAT` equals its frame's `date_time`. A file is a mosaic of the latest look at
each area over about 7 days, so one frame and its detections appear in several daily files,
whole in the first and clipped in later ones.
"""

from __future__ import annotations

import logging
import zipfile
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import shapefile
import shapely

from iceberg_forecast.region import REGION

logger = logging.getLogger(__name__)

DETECTIONS_SCHEMA = pa.schema(
    [
        ("observed_at", pa.timestamp("us", tz="UTC")),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("length_m", pa.float64()),
        ("area_m2", pa.float64()),
        ("sig_hh", pa.float64()),
        ("sig_hv", pa.float64()),
        ("ib_score", pa.float64()),
        ("icedist_km", pa.float64()),
        ("ais_km", pa.float64()),
        ("sat", pa.string()),
    ]
)
FRAMES_SCHEMA = pa.schema(
    [
        ("frame_time", pa.timestamp("us", tz="UTC")),
        ("geometry", pa.binary()),
    ]
)
DEDUP_KEY = ["observed_at", "lat", "lon"]

# Rule F9: a missing required field stops the fetch, a missing optional one is written as null.
REQUIRED_POINT_FIELDS = (
    "RECDAT",
    "lat",
    "lon",
    "IA_BLN",
    "BRGARE",
    "sig_hh",
    "sig_hv",
    "ib_score",
    "ais_chk",
    "sat",
)
OPTIONAL_POINT_FIELDS = ("icedist_km",)
REQUIRED_FRAME_FIELDS = ("date_time",)
# The source field of each float column of DETECTIONS_SCHEMA.
FLOAT_COLUMN_FIELDS = {
    "lat": "lat",
    "lon": "lon",
    "length_m": "IA_BLN",
    "area_m2": "BRGARE",
    "sig_hh": "sig_hh",
    "sig_hv": "sig_hv",
    "ib_score": "ib_score",
    "icedist_km": "icedist_km",
}


class MosaicFormatError(ValueError):
    """A mosaic zip lacks a layer or field the fetch needs, or holds a value it cannot read."""


@dataclass(frozen=True)
class Mosaic:
    """What one mosaic zip holds in the region."""

    # The columns of DETECTIONS_SCHEMA, one row per detection in the region.
    detections: pd.DataFrame
    # Each frame that touches the region, by its time, as the polygonal area it imaged.
    frames: dict[datetime, shapely.Geometry]


@dataclass(frozen=True)
class MonthExtract:
    """A month's mosaics merged, every detection and frame in it once (rule F5)."""

    detections: pa.Table
    frames: pa.Table


def read_mosaic(zip_path: Path) -> Mosaic:
    """The detections in the region and the frames touching it, from one mosaic zip.

    Raises `MosaicFormatError`, naming the file, when the zip cannot be read or lacks a
    required field (rule F9).
    """
    points_layer = zip_path.stem
    coverage_layer = points_layer.replace("iceberg_point", "satcov_poly", 1)
    try:
        return Mosaic(
            detections=_read_detections(zip_path, points_layer),
            frames=_read_frames(zip_path, coverage_layer),
        )
    except (
        shapefile.ShapefileException,
        shapefile.GeoJSON_Error,
        zipfile.BadZipFile,
        OSError,
    ) as exc:
        raise MosaicFormatError(f"Cannot read {zip_path.name}: {exc}") from exc


def extract_month(zip_paths: Iterable[Path]) -> MonthExtract:
    """The region's detections and frames over a month's mosaics, each once (rule F5).

    A detection carried by several files is kept from the earliest one, and a frame is the
    union of its polygons over all the files, since later files clip it.
    """
    mosaics = [read_mosaic(path) for path in sorted(zip_paths, key=lambda path: path.name)]

    detections = (
        pd.concat([mosaic.detections for mosaic in mosaics], ignore_index=True)
        .drop_duplicates(subset=DEDUP_KEY)
        .sort_values(DEDUP_KEY, ignore_index=True)
    )

    parts: dict[datetime, list[shapely.Geometry]] = defaultdict(list)
    for mosaic in mosaics:
        for frame_time, polygon in mosaic.frames.items():
            parts[frame_time].append(polygon)
    frame_times = sorted(parts)
    frames = pa.table(
        {
            "frame_time": frame_times,
            "geometry": [shapely.to_wkb(_union(parts[t])) for t in frame_times],
        },
        schema=FRAMES_SCHEMA,
    )

    return MonthExtract(
        detections=pa.Table.from_pandas(detections, schema=DETECTIONS_SCHEMA, preserve_index=False),
        frames=frames,
    )


def _read_detections(zip_path: Path, layer: str) -> pd.DataFrame:
    with shapefile.Reader(f"{zip_path}/{layer}.shp") as reader:
        present = {field.name for field in reader.fields[1:]}
        _require_fields(zip_path, layer, present, REQUIRED_POINT_FIELDS)
        names = [
            name for name in (*REQUIRED_POINT_FIELDS, *OPTIONAL_POINT_FIELDS) if name in present
        ]
        records = pd.DataFrame.from_records(
            [record.as_dict() for record in reader.iterRecords(fields=names)], columns=names
        )
    for name in OPTIONAL_POINT_FIELDS:
        if name not in present:
            logger.warning("%s has no %s field; written as null", zip_path.name, name)
            records[name] = None

    try:
        detections = pd.DataFrame(
            {
                "observed_at": pd.to_datetime(
                    records["RECDAT"], format="%Y-%m-%d %H:%M:%S", utc=True
                ),
                **{
                    column: records[field].astype("float64")
                    for column, field in FLOAT_COLUMN_FIELDS.items()
                },
                "ais_km": pd.Series(
                    [_ais_km(value) for value in records["ais_chk"]], dtype="float64"
                ),
                "sat": records["sat"],
            }
        )
    except (ValueError, TypeError) as exc:
        raise MosaicFormatError(f"{zip_path.name}: unreadable value in {layer}: {exc}") from exc

    in_region = REGION.contains(detections["lat"], detections["lon"])
    return detections[in_region].reset_index(drop=True)


def _ais_km(value: str | float | None) -> float | None:
    """The km to the nearest AIS ship track, None where no AIS data covered the detection.

    `ais_chk` is text ("NA" or a number) in most files and a float field in some.
    """
    if pd.isna(value) or value == "NA":
        return None
    return float(value)


def _read_frames(zip_path: Path, layer: str) -> dict[datetime, shapely.Geometry]:
    region = REGION.polygon
    parts: dict[datetime, list[shapely.Geometry]] = defaultdict(list)
    with shapefile.Reader(f"{zip_path}/{layer}.shp") as reader:
        present = {field.name for field in reader.fields[1:]}
        _require_fields(zip_path, layer, present, REQUIRED_FRAME_FIELDS)
        for shape_record in reader.iterShapeRecords(fields=list(REQUIRED_FRAME_FIELDS)):
            polygon = shapely.geometry.shape(shape_record.shape.__geo_interface__)
            # Few frame outlines cross themselves (1 of 234 in a May 2026 file). The
            # "structure" repair keeps only the imaged area, never stray lines or points. It
            # runs only where needed, as it takes 15 times as long as the check.
            if not polygon.is_valid:
                polygon = shapely.make_valid(polygon, method="structure", keep_collapsed=False)
            if polygon.intersects(region):
                frame_time = _frame_time(zip_path, shape_record.record["date_time"])
                parts[frame_time].append(polygon)
    return {frame_time: _union(polygons) for frame_time, polygons in parts.items()}


def _union(polygons: list[shapely.Geometry]) -> shapely.Geometry:
    # A valid geometry is its own union. union_all would still dissolve its parts, which
    # took 2.4 s of 3.7 s to read a May 2026 file.
    return polygons[0] if len(polygons) == 1 else shapely.union_all(polygons)


def _frame_time(zip_path: Path, date_time: str) -> datetime:
    try:
        return datetime.strptime(date_time, "%Y%m%d_%H%M%S").replace(tzinfo=UTC)
    except (ValueError, TypeError) as exc:
        raise MosaicFormatError(f"{zip_path.name}: unreadable frame time {date_time!r}") from exc


def _require_fields(zip_path: Path, layer: str, present: set[str], required: Iterable[str]) -> None:
    missing = [name for name in required if name not in present]
    if missing:
        raise MosaicFormatError(f"{zip_path.name}: layer {layer} has no {', '.join(missing)} field")
