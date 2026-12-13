"""Copernicus fetcher behaviour, offline.

The toolbox download is replaced by a fake server that lists real file names from the
dataset and serves the fixture (cut from the real 2026-04-25 mosaic) under each name.
"""
from __future__ import annotations

import fnmatch
import logging
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import bson
import pandas as pd
import pytest

from app.data import copernicus_fetcher
from app.data.copernicus_fetcher import CopernicusFetchError, fetch_observations
from app.data.land_mask import LandMask, LandMaskError
from app.data.parser import dataframe_to_observations
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

FIXTURE = Path(__file__).parent / "fixtures" / (
    "iceberg_point_iw_mosaic_202604180922-202604250917.zip"
)
FIXTURE_ROWS = 29
KEPT_ROWS = FIXTURE_ROWS - 2  # the ship and the island
SHIP_NAME = "NA-20260421-47.6243N-57.7312W"
DATASET_ROOT = (
    "s3://mdl-native-09/native/SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007/"
    "cmems_sat-si_arc_berg-point_nrt_iw_d_202007/"
)
# Real files, including Friday- and Sunday-ending neighbours of each Saturday file.
# No file ends on 2026-10-24, 2026-10-31 or 2026-11-07.
LISTING = [
    "2026/04/iceberg_point_iw_mosaic_202604170930-202604240840.zip",
    "2026/04/iceberg_point_iw_mosaic_202604180922-202604250917.zip",
    "2026/04/iceberg_point_iw_mosaic_202604190906-202604260812.zip",
    "2026/10/iceberg_point_iw_mosaic_202610091333-202610161055.zip",
    "2026/10/iceberg_point_iw_mosaic_202610111136-202610172028.zip",
    "2026/10/iceberg_point_iw_mosaic_202610111136-202610180814.zip",
    "2026/11/iceberg_point_iw_mosaic_202611081819-202611131023.zip",
    "2026/11/iceberg_point_iw_mosaic_202611081819-202611140933.zip",
    "2026/11/iceberg_point_iw_mosaic_202611081819-202611150922.zip",
    "2026/11/iceberg_point_iw_mosaic_202611141015-202611211014.zip",
    "2026/11/iceberg_point_iw_mosaic_202611221854-202611282028.zip",
    "2026/12/iceberg_point_iw_mosaic_202611271008-202612041005.zip",
    "2026/12/iceberg_point_iw_mosaic_202611281001-202612050955.zip",
]
LOGIN = {"username": "user", "password": "secret"}


@pytest.fixture()
def land(tmp_path) -> LandMask:
    return LandMask.open(write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)]))


@pytest.fixture()
def served(monkeypatch) -> list[str]:
    """Replace the toolbox download; returns the names of the files it served."""
    names: list[str] = []

    def fake_download(
        dataset_id: str, filter: str, out_dir: Path, username: str, password: str
    ) -> list[Path]:
        assert dataset_id == "cmems_sat-si_arc_berg-point_nrt_iw_d"
        assert (username, password) == (LOGIN["username"], LOGIN["password"])
        paths = []
        for key in LISTING:
            if fnmatch.fnmatchcase(DATASET_ROOT + key, filter):
                name = Path(key).name
                names.append(name)
                paths.append(_serve_fixture_as(out_dir / name))
        return paths

    monkeypatch.setattr(copernicus_fetcher, "_download", fake_download)
    return names


def _serve_fixture_as(path: Path) -> Path:
    window = FIXTURE.stem.removeprefix("iceberg_point_iw_mosaic_")
    new_window = path.stem.removeprefix("iceberg_point_iw_mosaic_")
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(path, "w") as dst:
        for member in src.namelist():
            dst.writestr(member.replace(window, new_window), src.read(member))
    return path


def _fetch(
    land: LandMask, today: date, weeks: int = 1, ship_filter_km: float = 2.0
) -> pd.DataFrame:
    return fetch_observations(
        weeks=weeks, ship_filter_km=ship_filter_km, land_mask=land, today=today, **LOGIN
    )


def test_maps_a_detection_to_nautical_units_and_a_synthetic_name(served, land):
    df = _fetch(land, today=date(2026, 4, 29))

    row = df[df["observed_at"] == datetime(2026, 4, 25, 9, 17, 17, tzinfo=UTC)].iloc[0]
    assert row["iceberg_name"] == "NA-20260425-47.9470N-47.4410W"
    assert row["latitude"] == 47.947049429937145
    assert row["longitude"] == -47.440977130978645
    assert row["length_nm"] == pytest.approx(56.71322938869296 / 1852)
    assert row["area_sqnm"] == pytest.approx(1978.46958190137 / 1852**2)
    assert row["width_nm"] is None
    assert row["source"] == "copernicus"
    assert row["feed"] == "iw"


def test_observations_can_be_written_to_mongodb(served, land):
    observations = dataframe_to_observations(_fetch(land, today=date(2026, 4, 29)))

    assert len(observations) == KEPT_ROWS
    for obs in observations:
        assert obs.scan_week == datetime(2026, 4, 25, tzinfo=UTC)
        bson.encode(obs.model_dump())


@pytest.mark.parametrize(
    ("ship_filter_km", "kept"),
    [(2.0, KEPT_ROWS), (0.0, KEPT_ROWS + 1)],
)
def test_drops_detections_within_the_ship_filter_distance(served, land, ship_filter_km, kept):
    df = _fetch(land, today=date(2026, 4, 29), ship_filter_km=ship_filter_km)

    assert len(df) == kept
    assert (SHIP_NAME in set(df["iceberg_name"])) == (kept == KEPT_ROWS + 1)
    assert "NA-20260425-47.9470N-47.4410W" in set(df["iceberg_name"])  # ais_chk 122.7 km


def test_picks_the_file_ending_on_each_of_the_last_saturdays(served, land):
    _fetch(land, today=date(2026, 12, 10), weeks=4)

    assert served == [
        "iceberg_point_iw_mosaic_202611281001-202612050955.zip",
        "iceberg_point_iw_mosaic_202611221854-202611282028.zip",
        "iceberg_point_iw_mosaic_202611141015-202611211014.zip",
        "iceberg_point_iw_mosaic_202611081819-202611140933.zip",
    ]


def test_on_a_saturday_picks_that_days_file(served, land):
    _fetch(land, today=date(2026, 4, 25))

    assert served == ["iceberg_point_iw_mosaic_202604180922-202604250917.zip"]


def test_skips_weeks_without_a_file_when_another_week_has_one(served, land, caplog):
    with caplog.at_level(logging.WARNING):
        df = _fetch(land, today=date(2026, 11, 10), weeks=4)

    assert served == ["iceberg_point_iw_mosaic_202610111136-202610172028.zip"]
    assert len(df) == KEPT_ROWS
    for missing in ("2026-11-07", "2026-10-31", "2026-10-24"):
        assert missing in caplog.text


def test_fails_when_no_week_has_a_file(served, land):
    with pytest.raises(CopernicusFetchError):
        _fetch(land, today=date(2026, 11, 10), weeks=3)


@pytest.mark.parametrize("login", [{"username": ""}, {"password": ""}])
def test_fails_before_downloading_when_the_login_is_missing(served, land, login):
    with pytest.raises(CopernicusFetchError, match="COPERNICUSMARINE_SERVICE_"):
        fetch_observations(
            weeks=1,
            ship_filter_km=2.0,
            land_mask=land,
            today=date(2026, 4, 29),
            **{**LOGIN, **login},
        )

    assert served == []


@pytest.mark.parametrize("island_in_mask", [True, False])
def test_drops_a_detection_whose_point_is_on_land(served, tmp_path, caplog, island_in_mask):
    polygons = [square(ISLAND_LAT, ISLAND_LON)] if island_in_mask else []
    land = LandMask.open(write_mask(tmp_path / "land.parquet", polygons))

    with caplog.at_level(logging.INFO):
        df = _fetch(land, today=date(2026, 4, 29))

    assert (ISLAND_DETECTION in set(df["iceberg_name"])) is not island_in_mask
    assert f"1 dropped as ships, {int(island_in_mask)} dropped as land" in caplog.text


def test_fails_when_a_detection_is_outside_the_land_mask(served, tmp_path):
    arctic_only = LandMask.open(write_mask(tmp_path / "land.parquet", [], lat_min=60.0))

    with pytest.raises(LandMaskError):
        _fetch(arctic_only, today=date(2026, 4, 29))
