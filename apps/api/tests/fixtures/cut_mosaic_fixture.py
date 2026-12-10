"""Cut the test fixture from the real Copernicus IW mosaic for the week ending 2026-04-25.

Usage:
    uv run --group ingest python tests/fixtures/cut_mosaic_fixture.py \
        <path to iceberg_point_iw_mosaic_202604180922-202604250917.zip>

The source file is in dataset cmems_sat-si_arc_berg-point_nrt_iw_d. The fixture keeps
these records unchanged, picked by their index in the source file:

- 0, at 2026-04-25 09:17:17, used for the unit-conversion check.
- Two detections from Sunday 2026-04-19 off West Greenland and five detections from
  2026-04-24 within 30 nm of them. They are in one scan but in two calendar weeks.
- Ten Newfoundland-area records with ais_chk "NA" and ten with a numeric ais_chk.

Every kept record has a unique synthetic name and time, so none collapse on upsert.

No real detection in this file or in the 2026-04-20 file is closer than 2 km to a
ship (the smallest ais_chk is 3.7 km), so one more Newfoundland record is copied with
its ais_chk set to "1.5" to exercise the ship filter.

The zip also holds a one-triangle satcov_poly layer, because the real zip has two
shapefiles and the reader must open the iceberg_point one.
"""
from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

import shapefile

WINDOW = "202604180922-202604250917"
POINTS = f"iceberg_point_iw_mosaic_{WINDOW}"
COVERAGE = f"satcov_poly_iw_mosaic_{WINDOW}"
CONVERSION_ROW = 0
SUNDAY_ROWS = [2966, 2967]
SAME_SCAN_NEIGHBOURS = [187, 192, 276, 279, 283]
NO_AIS_ROWS = [2159, 2168, 2663, 2664, 2665, 2666, 2667, 2668, 2669, 2670]
AIS_ROWS = [1, 3, 7, 8, 9, 10, 11, 2169, 2170, 2171]
KEEP = [CONVERSION_ROW, *SUNDAY_ROWS, *SAME_SCAN_NEIGHBOURS, *NO_AIS_ROWS, *AIS_ROWS]
SHIP_ROW = 2671
SHIP_ROW_AIS_KM = "1.5"


def main(source_zip: Path, out_dir: Path) -> Path:
    points = shapefile.Reader(f"{source_zip}/{POINTS}.shp")
    fields = points.fields[1:]
    records = [r.as_dict() for r in points.records()]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with shapefile.Writer(tmp_dir / POINTS, shapeType=shapefile.POINT) as w:
            w.fields = fields
            for i in KEEP:
                w.point(*points.shape(i).points[0])
                w.record(**records[i])
            w.point(*points.shape(SHIP_ROW).points[0])
            w.record(**{**records[SHIP_ROW], "ais_chk": SHIP_ROW_AIS_KM})

        coverage = shapefile.Reader(f"{source_zip}/{COVERAGE}.shp")
        with shapefile.Writer(tmp_dir / COVERAGE, shapeType=shapefile.POLYGON) as w:
            w.fields = coverage.fields[1:]
            w.poly([[(-50.0, 47.0), (-49.0, 47.0), (-49.5, 48.0), (-50.0, 47.0)]])
            w.record(**coverage.record(0).as_dict())

        prj = zipfile.ZipFile(source_zip).read(f"{POINTS}.prj")
        for name in (POINTS, COVERAGE):
            (tmp_dir / f"{name}.prj").write_bytes(prj)

        out = out_dir / f"iceberg_point_iw_mosaic_{WINDOW}.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(tmp_dir.iterdir()):
                info = zipfile.ZipInfo(path.name, date_time=(2026, 4, 25, 12, 18, 0))
                archive.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED)
    return out


if __name__ == "__main__":
    print(main(Path(sys.argv[1]), Path(__file__).parent))
