"""Cut a small test fixture from a real Copernicus Sentinel-1 IW mosaic zip.

Usage, from ml/:
    uv run python -m tests.fixtures.cut_iw_fixture <source zip> <detections to keep>

The fixture keeps the source's field definitions, the first detections that lie off
Newfoundland and Labrador, unchanged, and the outlines of the frames they belong to,
unchanged, under the source's file name.

iceberg_point_iw_mosaic_202005080911-202005150908.zip was cut with 5 detections from the file
of that name in dataset cmems_sat-si_arc_berg-point_nrt_iw_d. It is the 2020 format: whole
numbers where 2026 files have 15 decimals, "Sentinel-1" without the unit letter, and the
coverage layer's t_seconds as text.

iceberg_point_iw_mosaic_202604180922-202604250917.zip is a copy of the API's fixture, cut by
apps/api/tests/fixtures/cut_mosaic_fixture.py, and two things in it are planted, not real:

- Its last detection, at 47.62N 57.73W, is a copy of a real one whose ais_chk the cutter set
  to "1.5". The cutter says no real detection in the source file is within 2 km of a ship
  (the smallest ais_chk there is 3.7 km), so the fixture's only ship distance under 2.0 km is
  that planted 1.5 km.
- Its coverage layer is one triangle the cutter drew, (-50.0, 47.0), (-49.0, 47.0),
  (-49.5, 48.0), of area 0.5 square degrees, under the date_time of the source's first frame,
  20260425_091717. It is not that frame's outline.

The other 28 detections are real and unchanged.
"""

from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

import shapefile

from iceberg_forecast.region import FETCH_BOX


def main(source_zip: Path, keep: int, out_dir: Path) -> Path:
    points_layer = source_zip.stem
    coverage_layer = points_layer.replace("iceberg_point", "satcov_poly", 1)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        frame_times: set[str] = set()
        with (
            shapefile.Reader(f"{source_zip}/{points_layer}.shp") as source,
            shapefile.Writer(tmp_dir / points_layer, shapeType=source.shapeType) as out,
        ):
            out.fields = source.fields[1:]
            for shape_record in source.iterShapeRecords():
                record = shape_record.record.as_dict()
                if not FETCH_BOX.contains(record["lat"], record["lon"]):
                    continue
                out.shape(shape_record.shape)
                out.record(**record)
                # RECDAT "2020-05-15 09:08:42" is frame date_time "20200515_090842".
                frame_times.add(
                    record["RECDAT"].replace("-", "").replace(":", "").replace(" ", "_")
                )
                if len(out) == keep:
                    break

        with (
            shapefile.Reader(f"{source_zip}/{coverage_layer}.shp") as source,
            shapefile.Writer(tmp_dir / coverage_layer, shapeType=source.shapeType) as out,
        ):
            out.fields = source.fields[1:]
            for shape_record in source.iterShapeRecords():
                if shape_record.record["date_time"] in frame_times:
                    out.shape(shape_record.shape)
                    out.record(**shape_record.record.as_dict())

        with zipfile.ZipFile(source_zip) as archive:
            for layer in (points_layer, coverage_layer):
                (tmp_dir / f"{layer}.prj").write_bytes(archive.read(f"{layer}.prj"))

        out_path = out_dir / source_zip.name
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(tmp_dir.iterdir()):
                # A fixed date, so cutting the same source again gives the same bytes.
                info = zipfile.ZipInfo(path.name, date_time=(2026, 12, 16, 0, 0, 0))
                archive.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED)
    return out_path


if __name__ == "__main__":
    print(main(Path(sys.argv[1]), int(sys.argv[2]), Path(__file__).parent))
