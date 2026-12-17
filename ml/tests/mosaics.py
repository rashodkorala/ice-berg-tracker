"""Mosaic zips in the real Copernicus layout, written for tests.

Field definitions and every value a test does not set come from the 2026 fixture, so a
written zip differs from a real one only where a test says.
"""

from __future__ import annotations

import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import shapefile

FIXTURES = Path(__file__).parent / "fixtures"
# A real 2026 file cut down, with a planted ship distance and a planted frame; see
# fixtures/cut_iw_fixture.py.
PLANTED_2026 = FIXTURES / "iceberg_point_iw_mosaic_202604180922-202604250917.zip"
REAL_2020 = FIXTURES / "iceberg_point_iw_mosaic_202005080911-202005150908.zip"

type Ring = list[tuple[float, float]]


@dataclass(frozen=True)
class Detection:
    recdat: str
    lat: float
    lon: float
    ais_chk: str | float | None = "NA"


@dataclass(frozen=True)
class Frame:
    date_time: str
    # Outer rings, clockwise as the shapefile format wants them.
    rings: list[Ring]


def box_ring(west: float, south: float, east: float, north: float) -> Ring:
    return [(west, south), (west, north), (east, north), (east, south), (west, south)]


def write_mosaic(
    directory: Path,
    window: str,
    detections: list[Detection],
    frames: list[Frame],
    *,
    without_field: str | None = None,
    ais_chk_as_number: bool = False,
) -> Path:
    """Write `iceberg_point_iw_mosaic_<window>.zip` into `directory`.

    `without_field` leaves that field out of whichever layer has it. `ais_chk_as_number`
    makes ais_chk a number field, as one 2026 file of 91 has it.
    """
    points_layer = f"iceberg_point_iw_mosaic_{window}"
    coverage_layer = f"satcov_poly_iw_mosaic_{window}"
    fixture_points = f"{PLANTED_2026}/{PLANTED_2026.stem}.shp"
    fixture_coverage = (
        f"{PLANTED_2026}/{PLANTED_2026.stem.replace('iceberg_point', 'satcov_poly')}.shp"
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with shapefile.Reader(fixture_points) as fixture:
            point_fields = [field for field in fixture.fields[1:] if field.name != without_field]
            base_record = fixture.record(0).as_dict()
        if ais_chk_as_number:
            point_fields = [
                shapefile.Field("ais_chk", "N", 24, 15) if field.name == "ais_chk" else field
                for field in point_fields
            ]
        with shapefile.Writer(tmp_dir / points_layer, shapeType=shapefile.POINT) as out:
            out.fields = point_fields
            for detection in detections:
                record = {
                    **base_record,
                    "RECDAT": detection.recdat,
                    "lat": detection.lat,
                    "lon": detection.lon,
                    "ais_chk": detection.ais_chk,
                }
                out.point(detection.lon, detection.lat)
                out.record(**{field.name: record[field.name] for field in point_fields})

        with shapefile.Reader(fixture_coverage) as fixture:
            coverage_fields = [field for field in fixture.fields[1:] if field.name != without_field]
            base_record = fixture.record(0).as_dict()
        with shapefile.Writer(tmp_dir / coverage_layer, shapeType=shapefile.POLYGON) as out:
            out.fields = coverage_fields
            for frame in frames:
                record = {**base_record, "date_time": frame.date_time}
                out.poly(frame.rings)
                out.record(**{field.name: record[field.name] for field in coverage_fields})

        with zipfile.ZipFile(PLANTED_2026) as fixture:
            prj = fixture.read(f"{PLANTED_2026.stem}.prj")
        for layer in (points_layer, coverage_layer):
            (tmp_dir / f"{layer}.prj").write_bytes(prj)

        path = directory / f"{points_layer}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for member in sorted(tmp_dir.iterdir()):
                archive.write(member, member.name)
    return path
