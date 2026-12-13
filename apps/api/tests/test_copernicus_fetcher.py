"""Copernicus fetcher behaviour, offline.

The toolbox download is replaced by a fake server that lists real file names from each
feed's dataset and serves that feed's fixture (cut from its real 2026-04-25 mosaic) under
each name.
"""
from __future__ import annotations

import fnmatch
import logging
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import bson
import pandas as pd
import pytest

from app.data import copernicus_fetcher
from app.data.copernicus_fetcher import CopernicusFetchError, FetchResult, fetch_observations
from app.data.land_mask import LandMask, LandMaskError
from app.data.parser import dataframe_to_observations
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

FIXTURES = Path(__file__).parent / "fixtures"
SHIP_NAME = "NA-20260421-47.6243N-57.7312W"
# Rows each fixture keeps after the ship filter and the test island: the IW one holds a
# ship and the island; the EW and RCM ones hold neither.
KEPT = {"iw": 29 - 2, "ew": 6, "rcm": 6}
PRODUCT_ROOT = "s3://mdl-native-09/native/SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007/"


@dataclass(frozen=True)
class Dataset:
    root: str
    fixture: Path
    # Real files, as of 2026-12-13, including neighbours of each Saturday file. No feed
    # has a file ending on 2026-10-24, 2026-10-31 or 2026-11-07, and RADARSAT has none
    # ending on 2026-12-12.
    listing: list[str]


DATASETS = {
    "cmems_sat-si_arc_berg-point_nrt_iw_d": Dataset(
        root=PRODUCT_ROOT + "cmems_sat-si_arc_berg-point_nrt_iw_d_202007/",
        fixture=FIXTURES / "iceberg_point_iw_mosaic_202604180922-202604250917.zip",
        listing=[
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
            "2026/12/iceberg_point_iw_mosaic_202612041001-202612110958.zip",
            "2026/12/iceberg_point_iw_mosaic_202612050951-202612120854.zip",
        ],
    ),
    "cmems_sat-si_arc_berg-point_nrt_ew_d": Dataset(
        root=PRODUCT_ROOT + "cmems_sat-si_arc_berg-point_nrt_ew_d_202007/",
        fixture=FIXTURES / "iceberg_point_ew_mosaic_202604210444-202604250415.zip",
        listing=[
            "2026/04/iceberg_point_ew_mosaic_202604200542-202604240420.zip",
            "2026/04/iceberg_point_ew_mosaic_202604210444-202604250415.zip",
            "2026/04/iceberg_point_ew_mosaic_202604220525-202604260453.zip",
            "2026/10/iceberg_point_ew_mosaic_202610130710-202610170413.zip",
            "2026/10/iceberg_point_ew_mosaic_202610140752-202610180724.zip",
            "2026/10/iceberg_point_ew_mosaic_202610261249-202610301216.zip",
            "2026/11/iceberg_point_ew_mosaic_202611042026-202611081956.zip",
            "2026/11/iceberg_point_ew_mosaic_202611100817-202611140748.zip",
            "2026/11/iceberg_point_ew_mosaic_202611170901-202611210738.zip",
            "2026/11/iceberg_point_ew_mosaic_202611240711-202611280412.zip",
            "2026/12/iceberg_point_ew_mosaic_202612011111-202612051043.zip",
            "2026/12/iceberg_point_ew_mosaic_202612080426-202612120355.zip",
        ],
    ),
    "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr": Dataset(
        root=PRODUCT_ROOT + "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr_202511/",
        fixture=FIXTURES / "iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
        listing=[
            "2026/04/iceberg_point_rcmln_mosaic_202604200358-202604240327.zip",
            "2026/04/iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
            "2026/04/iceberg_point_rcmln_mosaic_202604220548-202604260432.zip",
            "2026/10/iceberg_point_rcmln_mosaic_202610130349-202610170108.zip",
            "2026/10/iceberg_point_rcmln_mosaic_202610140116-202610180011.zip",
            "2026/10/iceberg_point_rcmln_mosaic_202610260357-202610300008.zip",
            "2026/11/iceberg_point_rcmln_mosaic_202611042318-202611082318.zip",
            "2026/11/iceberg_point_rcmln_mosaic_202611100108-202611140003.zip",
            "2026/11/iceberg_point_rcmln_mosaic_202611170247-202611210236.zip",
            "2026/11/iceberg_point_rcmln_mosaic_202611240404-202611280239.zip",
            "2026/12/iceberg_point_rcmln_mosaic_202612010425-202612050228.zip",
            "2026/12/iceberg_point_rcmln_mosaic_202612060238-202612100206.zip",
        ],
    ),
}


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
        assert (username, password) == (LOGIN["username"], LOGIN["password"])
        dataset = DATASETS[dataset_id]
        paths = []
        for key in dataset.listing:
            if fnmatch.fnmatchcase(dataset.root + key, filter):
                name = Path(key).name
                names.append(name)
                paths.append(_serve_as(dataset.fixture, out_dir / name))
        return paths

    monkeypatch.setattr(copernicus_fetcher, "_download", fake_download)
    return names


def _serve_as(fixture: Path, path: Path) -> Path:
    window = fixture.stem.rsplit("_", 1)[1]
    new_window = path.stem.rsplit("_", 1)[1]
    with zipfile.ZipFile(fixture) as src, zipfile.ZipFile(path, "w") as dst:
        for member in src.namelist():
            dst.writestr(member.replace(window, new_window), src.read(member))
    return path


def _fetch(
    land: LandMask, today: date, weeks: int = 1, ship_filter_km: float = 2.0
) -> FetchResult:
    return fetch_observations(
        weeks=weeks, ship_filter_km=ship_filter_km, land_mask=land, today=today, **LOGIN
    )


def _rows_per_feed(df: pd.DataFrame) -> dict[str, int]:
    return df.groupby("feed").size().to_dict()


# The first record of each real 2026-04-25 mosaic, as the shapefile gives it.
@pytest.mark.parametrize(
    ("feed", "observed_at", "name", "lat", "lon", "length_m", "area_m2"),
    [
        (
            "iw",
            datetime(2026, 4, 25, 9, 17, 17, tzinfo=UTC),
            "NA-20260425-47.9470N-47.4410W",
            47.947049429937145,
            -47.440977130978645,
            56.71322938869296,
            1978.46958190137,
        ),
        (
            "ew",
            datetime(2026, 4, 25, 4, 14, 36, tzinfo=UTC),
            "NA-20260425-70.9047N-32.9695E",
            70.90471974174581,
            32.969515119339206,
            195.290105241638,
            13765.228647178134,
        ),
        (
            "rcm",
            datetime(2026, 4, 24, 21, 29, 18, tzinfo=UTC),
            "NA-20260424-66.0844N-56.6729W",
            66.08441122302416,
            -56.67291039205359,
            208.5874815318165,
            26602.26465992791,
        ),
    ],
)
def test_maps_each_feeds_detection_to_nautical_units_and_tags_its_feed(
    served, land, feed, observed_at, name, lat, lon, length_m, area_m2
):
    df = _fetch(land, today=date(2026, 4, 29)).observations

    row = df[df["observed_at"] == observed_at].iloc[0]
    assert row["iceberg_name"] == name
    assert row["latitude"] == lat
    assert row["longitude"] == lon
    assert row["length_nm"] == pytest.approx(length_m / 1852)
    assert row["area_sqnm"] == pytest.approx(area_m2 / 1852**2)
    assert row["width_nm"] is None
    assert row["source"] == "copernicus"
    assert row["feed"] == feed


def test_fetches_every_feed(served, land):
    result = _fetch(land, today=date(2026, 4, 29))

    assert _rows_per_feed(result.observations) == KEPT
    assert result.missing_feeds == ()


def test_observations_can_be_written_to_mongodb(served, land):
    observations = dataframe_to_observations(_fetch(land, today=date(2026, 4, 29)).observations)

    assert len(observations) == sum(KEPT.values())
    assert {obs.feed for obs in observations} == {"iw", "ew", "rcm"}
    for obs in observations:
        assert obs.scan_week == datetime(2026, 4, 25, tzinfo=UTC)
        bson.encode(obs.model_dump())


@pytest.mark.parametrize(
    ("ship_filter_km", "kept"),
    [(2.0, KEPT["iw"]), (0.0, KEPT["iw"] + 1)],
)
def test_drops_detections_within_the_ship_filter_distance(served, land, ship_filter_km, kept):
    df = _fetch(land, today=date(2026, 4, 29), ship_filter_km=ship_filter_km).observations

    assert _rows_per_feed(df)["iw"] == kept
    assert (SHIP_NAME in set(df["iceberg_name"])) == (kept == KEPT["iw"] + 1)
    assert "NA-20260425-47.9470N-47.4410W" in set(df["iceberg_name"])  # ais_chk 122.7 km


def test_picks_each_feeds_file_ending_on_each_of_the_last_saturdays(served, land):
    _fetch(land, today=date(2026, 12, 10), weeks=4)

    assert served == [
        "iceberg_point_iw_mosaic_202611281001-202612050955.zip",
        "iceberg_point_iw_mosaic_202611221854-202611282028.zip",
        "iceberg_point_iw_mosaic_202611141015-202611211014.zip",
        "iceberg_point_iw_mosaic_202611081819-202611140933.zip",
        "iceberg_point_ew_mosaic_202612011111-202612051043.zip",
        "iceberg_point_ew_mosaic_202611240711-202611280412.zip",
        "iceberg_point_ew_mosaic_202611170901-202611210738.zip",
        "iceberg_point_ew_mosaic_202611100817-202611140748.zip",
        "iceberg_point_rcmln_mosaic_202612010425-202612050228.zip",
        "iceberg_point_rcmln_mosaic_202611240404-202611280239.zip",
        "iceberg_point_rcmln_mosaic_202611170247-202611210236.zip",
        "iceberg_point_rcmln_mosaic_202611100108-202611140003.zip",
    ]


def test_on_a_saturday_picks_that_days_files(served, land):
    _fetch(land, today=date(2026, 4, 25))

    assert served == [
        "iceberg_point_iw_mosaic_202604180922-202604250917.zip",
        "iceberg_point_ew_mosaic_202604210444-202604250415.zip",
        "iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
    ]


def test_skips_a_feeds_weeks_without_a_file_when_another_week_has_one(served, land, caplog):
    with caplog.at_level(logging.WARNING):
        result = _fetch(land, today=date(2026, 11, 10), weeks=4)

    assert served == [
        "iceberg_point_iw_mosaic_202610111136-202610172028.zip",
        "iceberg_point_ew_mosaic_202610130710-202610170413.zip",
        "iceberg_point_rcmln_mosaic_202610130349-202610170108.zip",
    ]
    assert _rows_per_feed(result.observations) == KEPT
    assert result.missing_feeds == ()
    for label in ("Sentinel-1 IW", "Sentinel-1 EW", "RADARSAT Constellation"):
        for missing in ("2026-11-07", "2026-10-31", "2026-10-24"):
            assert f"No {label} mosaic ends on {missing}; skipping that week" in caplog.text


def test_returns_the_other_feeds_when_one_has_no_file_for_any_week(served, land):
    # On 2026-12-13 RADARSAT's newest file ended on 2026-12-10.
    result = _fetch(land, today=date(2026, 12, 13))

    assert _rows_per_feed(result.observations) == {"iw": KEPT["iw"], "ew": KEPT["ew"]}
    assert [feed.key for feed in result.missing_feeds] == ["rcm"]


def test_fails_when_no_feed_has_a_file_for_any_week(served, land):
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
        df = _fetch(land, today=date(2026, 4, 29)).observations

    assert (ISLAND_DETECTION in set(df["iceberg_name"])) is not island_in_mask
    kept_iw = KEPT["iw"] + (not island_in_mask)
    for line in (
        f"Sentinel-1 IW scan ending 2026-04-25: {kept_iw} detections kept, "
        f"1 dropped as ships, {int(island_in_mask)} dropped as land",
        "Sentinel-1 EW scan ending 2026-04-25: 6 detections kept, "
        "0 dropped as ships, 0 dropped as land",
        "RADARSAT Constellation scan ending 2026-04-25: 6 detections kept, "
        "0 dropped as ships, 0 dropped as land",
    ):
        assert line in caplog.text


def test_fails_when_a_detection_is_outside_the_land_mask(served, tmp_path):
    arctic_only = LandMask.open(write_mask(tmp_path / "land.parquet", [], lat_min=60.0))

    with pytest.raises(LandMaskError):
        _fetch(arctic_only, today=date(2026, 4, 29))
