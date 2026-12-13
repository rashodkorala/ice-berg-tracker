"""The land mask says which points lie on land and refuses to guess for points it does not cover."""
from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely

from app.data.land_mask import LandMask, LandMaskError
from tests.land import ISLAND_LAT, ISLAND_LON, square, write_mask


@pytest.fixture()
def island(tmp_path) -> LandMask:
    return LandMask.open(write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)]))


def test_a_point_on_an_island_or_its_shore_is_land_and_the_water_around_it_is_not(island):
    on_land = island.on_land(
        [ISLAND_LAT, ISLAND_LAT + 0.003, ISLAND_LAT + 0.004, 60.0],
        [ISLAND_LON, ISLAND_LON, ISLAND_LON, -50.0],
    )

    # The island's middle, its north shore, 110 m north of it, and far away.
    assert on_land.tolist() == [True, True, False, False]


def test_no_points_have_no_land(island):
    assert island.on_land([], []).tolist() == []


def test_a_mask_without_polygons_calls_every_covered_point_water(tmp_path):
    mask = LandMask.open(write_mask(tmp_path / "land.parquet", []))

    assert mask.on_land([ISLAND_LAT, 89.0], [ISLAND_LON, 0.0]).tolist() == [False, False]


def test_finds_land_whose_polygon_is_centred_in_a_neighbouring_tile(tmp_path):
    # 1.9 degrees on a side, centred in the tile at 50N 61W.
    mask = LandMask.open(
        write_mask(tmp_path / "land.parquet", [shapely.box(-61.5, 49.5, -59.6, 51.4)])
    )

    # Inside its south-east and north-west corners (tiles 49N 60W and 51N 62W), and just
    # past its east edge.
    assert mask.on_land([49.6, 51.3, 50.0], [-59.7, -61.4, -59.5]).tolist() == [True, True, False]


def test_finds_land_across_many_tiles_and_row_groups(tmp_path):
    centres = [(lat, lon) for lat in range(41, 89, 4) for lon in range(-179, 180, 7)]
    # Each island sits on a tile corner, so it reaches into four tiles.
    path = write_mask(
        tmp_path / "land.parquet",
        [square(lat, lon) for lat, lon in centres],
        row_group_bytes=1024,
    )
    assert pq.ParquetFile(path).metadata.num_row_groups > 20
    mask = LandMask.open(path)

    on_island = [(lat - 0.002, lon - 0.002) for lat, lon in centres]
    off_island = [(lat + 0.01, lon) for lat, lon in centres]
    lat, lon = zip(*on_island, *off_island, strict=True)
    on_land = mask.on_land(list(lat), list(lon))

    assert on_land.tolist() == [True] * len(centres) + [False] * len(centres)


@pytest.mark.parametrize(
    ("lat", "lon"),
    [(39.99, -50.0), (90.5, 0.0), (50.0, 180.5), (50.0, -180.5), (float("nan"), -50.0)],
)
def test_refuses_to_answer_for_a_point_it_does_not_cover(island, lat, lon):
    with pytest.raises(LandMaskError):
        island.on_land([ISLAND_LAT, lat], [ISLAND_LON, lon])


def test_refuses_to_open_a_missing_file(tmp_path):
    with pytest.raises(LandMaskError):
        LandMask.open(tmp_path / "missing.parquet")


def test_refuses_to_open_a_parquet_file_that_is_not_a_land_mask(tmp_path):
    path = tmp_path / "other.parquet"
    pq.write_table(pa.table({"x": [1]}), path)

    with pytest.raises(LandMaskError):
        LandMask.open(path)


def test_refuses_to_write_a_polygon_two_degrees_wide(tmp_path):
    path = tmp_path / "land.parquet"

    with pytest.raises(ValueError):
        write_mask(path, [shapely.box(-62.0, 50.0, -60.0, 50.5)])
    assert not path.exists()
