"""The build script turns an OSM land polygon download into a land mask, offline."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
import shapefile

from app.data.land_mask import LandMask
from scripts.build_land_mask import build

README = """PACKAGE CONTENT
===============

Date of the data used is 2026-12-12T21:00:00Z
"""
# Clockwise rings, as shapefiles store outer rings.
ISLAND = [(-58.76, 50.75), (-58.76, 50.76), (-58.75, 50.76), (-58.75, 50.75), (-58.76, 50.75)]
STRADDLING_40N = [(-70.0, 39.9), (-70.0, 40.1), (-69.9, 40.1), (-69.9, 39.9), (-70.0, 39.9)]
SOUTH_OF_40N = [(-70.0, 30.0), (-70.0, 30.1), (-69.9, 30.1), (-69.9, 30.0), (-70.0, 30.0)]
# A ring that crosses itself: two triangles meeting at 60.05N 40.05W.
BOW_TIE = [(-40.1, 60.0), (-40.1, 60.1), (-40.0, 60.0), (-40.0, 60.1), (-40.1, 60.0)]


def _osm_zip(path: Path, readme: str = README) -> Path:
    layer = path.parent / "land_polygons"
    with shapefile.Writer(layer, shapeType=shapefile.POLYGON) as writer:
        writer.field("FID", "N")
        for i, ring in enumerate([ISLAND, STRADDLING_40N, SOUTH_OF_40N, BOW_TIE]):
            writer.poly([ring])
            writer.record(i)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("land-polygons-split-4326/README.txt", readme)
        for ext in (".shp", ".shx", ".dbf"):
            archive.write(layer.with_suffix(ext), f"land-polygons-split-4326/land_polygons{ext}")
    return path


def test_builds_a_mask_of_the_land_from_latitude_40_north(tmp_path):
    out = tmp_path / "mask" / "land_mask.parquet"

    build(_osm_zip(tmp_path / "land-polygons-split-4326.zip"), out)

    mask = LandMask.open(out)
    assert (mask.info.lat_min, mask.info.lat_max) == (40.0, 90.0)
    assert mask.info.osm_data_date == "2026-12-12T21:00:00Z"
    assert "ODbL" in mask.info.license
    # The island, the part of the straddling polygon north of 40N, one bow-tie triangle,
    # and open water.
    on_land = mask.on_land([50.755, 40.05, 60.05, 55.0], [-58.755, -69.95, -40.09, -50.0])
    assert on_land.tolist() == [True, True, True, False]


def test_fails_when_the_download_does_not_say_how_old_its_data_is(tmp_path):
    out = tmp_path / "land_mask.parquet"

    with pytest.raises(ValueError):
        build(_osm_zip(tmp_path / "osm.zip", readme="PACKAGE CONTENT\n"), out)
    assert not out.exists()
