"""Read Copernicus Sentinel-1 IW mosaic zips into the fetch box's detections and radar frames.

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
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pandas as pd
import pyarrow as pa
import shapefile
import shapely

from iceberg_forecast.region import FETCH_BOX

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
    """What one mosaic zip holds in the fetch box."""

    # The columns of DETECTIONS_SCHEMA, one row per detection in the box.
    detections: pd.DataFrame
    # Each frame that touches the box, by its time, as the polygonal area it imaged.
    frames: dict[datetime, shapely.Geometry]
    # The frames whose rings touch the box but enclose no area, so they have no outline.
    frames_without_area: frozenset[datetime]


@dataclass(frozen=True)
class MonthExtract:
    """A month's mosaics merged, every detection and frame in it once (rule F5)."""

    detections: pa.Table
    frames: pa.Table
    # Frames left out because their rings enclose no area in any of the month's files.
    frames_without_area: int


def read_mosaic(zip_path: Path) -> Mosaic:
    """The detections in the fetch box and the frames touching it, from one mosaic zip.

    Raises `MosaicFormatError`, naming the file, when the zip cannot be read or lacks a
    required field (rule F9).
    """
    points_layer = zip_path.stem
    coverage_layer = points_layer.replace("iceberg_point", "satcov_poly", 1)
    try:
        frames, frames_without_area = _read_frames(zip_path, coverage_layer)
        return Mosaic(
            detections=_read_detections(zip_path, points_layer),
            frames=frames,
            frames_without_area=frames_without_area,
        )
    except (
        shapefile.ShapefileException,
        shapefile.GeoJSON_Error,
        zipfile.BadZipFile,
        OSError,
    ) as exc:
        raise MosaicFormatError(f"Cannot read {zip_path.name}: {exc}") from exc


def extract_month(zip_paths: Iterable[Path]) -> MonthExtract:
    """The fetch box's detections and frames over a month's mosaics, each once (rule F5).

    A detection carried by several files is kept from the earliest one, and a frame is the
    union of its polygons over all the files, since later files clip it. A frame whose rings
    enclose no area in every file that carries it is left out and counted.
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

    without_area = set().union(*(mosaic.frames_without_area for mosaic in mosaics))
    return MonthExtract(
        detections=pa.Table.from_pandas(detections, schema=DETECTIONS_SCHEMA, preserve_index=False),
        frames=frames,
        frames_without_area=len(without_area - parts.keys()),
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

    in_box = FETCH_BOX.contains(detections["lat"], detections["lon"])
    return detections[in_box].reset_index(drop=True)


def _ais_km(value: str | float | None) -> float | None:
    """The km to the nearest AIS ship track, None where no AIS data covered the detection.

    `ais_chk` is text ("NA" or a number) in most files and a float field in some.
    """
    if pd.isna(value) or value == "NA":
        return None
    return float(value)


def _read_frames(
    zip_path: Path, layer: str
) -> tuple[dict[datetime, shapely.Geometry], frozenset[datetime]]:
    """The outline of each frame touching the box, and the frames touching it whose rings
    enclose no area. A frame's records are its parts, so a frame has no area only when none
    of its records has any."""
    box = FETCH_BOX.polygon
    parts: dict[datetime, list[shapely.Geometry]] = defaultdict(list)
    without_area: set[datetime] = set()
    with shapefile.Reader(f"{zip_path}/{layer}.shp") as reader:
        present = {field.name for field in reader.fields[1:]}
        _require_fields(zip_path, layer, present, REQUIRED_FRAME_FIELDS)
        for shape_record in reader.iterShapeRecords(fields=list(REQUIRED_FRAME_FIELDS)):
            frame_time = _frame_time(zip_path, shape_record.record["date_time"])
            shape = shape_record.shape
            try:
                outline = frame_outline(shape.points, shape.parts)
            except ValueError as exc:
                raise MosaicFormatError(
                    f"{zip_path.name}: frame {shape_record.record['date_time']} has no "
                    f"valid outline: {exc}"
                ) from exc
            if outline.is_empty:
                if _rings_touch(shape.points, shape.parts, box):
                    without_area.add(frame_time)
            elif outline.intersects(box):
                parts[frame_time].append(outline)
    frames = {frame_time: _union(polygons) for frame_time, polygons in parts.items()}
    return frames, frozenset(without_area - frames.keys())


def frame_outline(
    points: Sequence[Sequence[float]], ring_starts: Sequence[int]
) -> shapely.Geometry:
    """The area a frame imaged, from its shape's points and the index where each ring starts.

    The shapefile format makes clockwise rings outer rings and counter-clockwise rings holes.
    Copernicus writes many outer rings counter-clockwise, so a counter-clockwise ring that
    lies in no outer ring is an outer ring too, and a frame with no clockwise ring is all
    outer rings. A hole belongs to the smallest outer ring around a point inside it. A ring
    that encloses no area, such as a collapsed spike that runs out and back along one line,
    adds nothing and is skipped: pyshp's ring organiser cannot place such a ring and fails
    on it (2021-07). The outline is empty when no ring encloses any area.

    Raises `ValueError` when a ring has a coordinate that is not a finite number.
    """
    rings = _rings(points, ring_starts)
    if not all(np.isfinite(ring).all() for ring in rings):
        raise ValueError("a ring has a coordinate that is not a finite number")
    outer: list[shapely.Geometry] = []
    holes: list[shapely.Geometry] = []
    for ring in rings:
        area = _ring_area(ring)
        if area.is_empty:
            continue
        (holes if shapefile.signed_area(ring.tolist()) >= 0 else outer).append(area)
    if not outer:
        outer, holes = holes, []

    tree = shapely.STRtree(outer)
    holes_of: dict[int, list[shapely.Geometry]] = defaultdict(list)
    for hole in holes:
        around = tree.query(hole.representative_point(), predicate="within")
        if len(around) == 0:
            outer.append(hole)
        else:
            parent = min(around, key=lambda index: outer[index].area)
            holes_of[int(parent)].append(hole)
    pieces = [
        shapely.difference(ring, shapely.union_all(holes_of[index])) if index in holes_of else ring
        for index, ring in enumerate(outer)
    ]
    return shapely.union_all(pieces) if pieces else shapely.Polygon()


def _rings(
    points: Sequence[Sequence[float]], ring_starts: Sequence[int]
) -> list[npt.NDArray[np.float64]]:
    """A shape's rings, from its points and the index where each ring starts."""
    vertices = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    ends = [*ring_starts[1:], len(vertices)]
    return [vertices[start:end] for start, end in zip(ring_starts, ends, strict=True)]


def _rings_touch(
    points: Sequence[Sequence[float]], ring_starts: Sequence[int], box: shapely.Geometry
) -> bool:
    """Whether any of a shape's rings, taken as a line, touches the box."""
    lines = [ring for ring in _rings(points, ring_starts) if len(ring) >= 2]
    return bool(lines) and shapely.MultiLineString(lines).intersects(box)


def _ring_area(ring: npt.NDArray[np.float64]) -> shapely.Geometry:
    """The area a closed ring encloses, empty when it encloses none."""
    if len(ring) < 4:
        return shapely.Polygon()
    polygon = shapely.Polygon(ring)
    # Few rings cross themselves (1 frame of 234 in a May 2026 file). The "structure" repair
    # keeps only the enclosed area, never stray lines or points. It runs only where needed,
    # as it takes 15 times as long as the check.
    if not polygon.is_valid:
        polygon = shapely.make_valid(polygon, method="structure", keep_collapsed=False)
    return polygon if polygon.area > 0 else shapely.Polygon()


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
