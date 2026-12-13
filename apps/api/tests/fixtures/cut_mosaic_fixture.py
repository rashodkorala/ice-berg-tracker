"""Cut a test fixture from a real Copernicus mosaic for the week ending 2026-04-25.

Usage:
    uv run --group ingest python tests/fixtures/cut_mosaic_fixture.py <path to source zip>

The source zip is one of these, from product SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007:

- iceberg_point_iw_mosaic_202604180922-202604250917.zip (cmems_sat-si_arc_berg-point_nrt_iw_d)
- iceberg_point_ew_mosaic_202604210444-202604250415.zip (cmems_sat-si_arc_berg-point_nrt_ew_d)
- iceberg_point_rcmln_mosaic_202604210717-202604250231.zip
  (cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr)

Each fixture keeps the records listed in CUTS unchanged, picked by their index in the
source file. Every kept record has a unique synthetic name and time, so none collapse on
upsert.

IW keeps:

- 0, at 2026-04-25 09:17:17, used for the unit-conversion check.
- Two detections from Sunday 2026-04-19 off West Greenland and five detections from
  2026-04-24 within 30 nm of them. They are in one scan but in two calendar weeks.
- Ten Newfoundland-area records with ais_chk "NA" and ten with a numeric ais_chk.

No real detection in the IW file or in the 2026-04-20 IW file is closer than 2 km to a
ship (the smallest ais_chk is 3.7 km), so one more Newfoundland record is copied with
its ais_chk set to "1.5" to exercise the ship filter.

EW keeps 0 (2026-04-25 04:14:36 in the Barents Sea, for the unit-conversion check), 1545
(the southernmost, 55.7N off Cape Farewell), three off South Greenland and 1869, its only
Labrador Sea record with ais_chk "NA".

RCM keeps 0 (2026-04-24 21:29:18 in Davis Strait, for the unit-conversion check), 1411
(the southernmost, 50.7N in the Strait of Belle Isle), three off Labrador and Greenland
and 1034, with ais_chk "NA".

The zip also holds a one-triangle satcov_poly layer, because the real zip has two
shapefiles and the reader must open the iceberg_point one.

Rerunning the script on the same source changes only the write date in each DBF header.
"""
from __future__ import annotations

import re
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import shapefile


@dataclass(frozen=True)
class Cut:
    window: str
    keep: list[int]
    # A record copied with its ais_chk set to SHIP_AIS_KM, or None for no such copy.
    ship_row: int | None = None


SHIP_AIS_KM = "1.5"
# Keyed by the satellite code in the file name, such as "ew" in iceberg_point_ew_mosaic_*.
CUTS = {
    "iw": Cut(
        window="202604180922-202604250917",
        keep=[
            0,  # unit conversion
            *[2966, 2967],  # Sunday 2026-04-19
            *[187, 192, 276, 279, 283],  # their neighbours on 2026-04-24
            *[2159, 2168, 2663, 2664, 2665, 2666, 2667, 2668, 2669, 2670],  # ais_chk "NA"
            *[1, 3, 7, 8, 9, 10, 11, 2169, 2170, 2171],  # numeric ais_chk
        ],
        ship_row=2671,
    ),
    "ew": Cut(window="202604210444-202604250415", keep=[0, 1545, 1367, 1368, 1369, 1869]),
    "rcmln": Cut(window="202604210717-202604250231", keep=[0, 1411, 268, 269, 349, 1034]),
}
SOURCE_NAME = re.compile(r"iceberg_point_(?P<code>[a-z]+)_mosaic_(?P<window>[0-9-]+)")


def main(source_zip: Path, out_dir: Path) -> Path:
    match = SOURCE_NAME.fullmatch(source_zip.stem)
    if match is None or match["code"] not in CUTS:
        raise SystemExit(f"Not a mosaic this script cuts: {source_zip.name}")
    code = match["code"]
    cut = CUTS[code]
    if match["window"] != cut.window:
        raise SystemExit(f"Expected the {code} mosaic for window {cut.window}")
    points_layer = f"iceberg_point_{code}_mosaic_{cut.window}"
    coverage_layer = f"satcov_poly_{code}_mosaic_{cut.window}"

    points = shapefile.Reader(f"{source_zip}/{points_layer}.shp")
    fields = points.fields[1:]
    records = [r.as_dict() for r in points.records()]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with shapefile.Writer(tmp_dir / points_layer, shapeType=shapefile.POINT) as w:
            w.fields = fields
            for i in cut.keep:
                w.point(*points.shape(i).points[0])
                w.record(**records[i])
            if cut.ship_row is not None:
                w.point(*points.shape(cut.ship_row).points[0])
                w.record(**{**records[cut.ship_row], "ais_chk": SHIP_AIS_KM})

        coverage = shapefile.Reader(f"{source_zip}/{coverage_layer}.shp")
        with shapefile.Writer(tmp_dir / coverage_layer, shapeType=shapefile.POLYGON) as w:
            w.fields = coverage.fields[1:]
            w.poly([[(-50.0, 47.0), (-49.0, 47.0), (-49.5, 48.0), (-50.0, 47.0)]])
            w.record(**coverage.record(0).as_dict())

        prj = zipfile.ZipFile(source_zip).read(f"{points_layer}.prj")
        for name in (points_layer, coverage_layer):
            (tmp_dir / f"{name}.prj").write_bytes(prj)

        out = out_dir / source_zip.name
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(tmp_dir.iterdir()):
                info = zipfile.ZipInfo(path.name, date_time=(2026, 4, 25, 12, 18, 0))
                archive.writestr(info, path.read_bytes(), zipfile.ZIP_DEFLATED)
    return out


if __name__ == "__main__":
    print(main(Path(sys.argv[1]), Path(__file__).parent))
