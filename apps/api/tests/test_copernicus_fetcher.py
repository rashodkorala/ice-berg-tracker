"""Copernicus fetcher behaviour, offline.

The toolbox download is replaced by the fake in tests/fake_copernicus.py, listing real file
names from each feed's dataset and serving that feed's fixture (cut from its real
2026-04-25 mosaic) under each name.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime

import bson
import pandas as pd
import pytest

from app.data.copernicus_fetcher import (
    CopernicusFetchError,
    CopernicusLogin,
    FetchedScan,
    fetch_scan,
    lookback_dates,
    scans_to_fetch,
)
from app.data.fixed_targets import CURRENT_PARAMETERS, FixedTargetList
from app.data.land_mask import LandMask, LandMaskError
from app.data.parser import dataframe_to_observations
from app.models import ScanKey
from tests.fake_copernicus import LOGIN, FakeCopernicus, dataset_id, fixture, install
from tests.fixed import target
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

SHIP_NAME = "NA-20260421-47.6243N-57.7312W"
# Rows each fixture keeps after the ship filter and the test island: the IW one holds a
# ship and the island; the EW and RCM ones hold neither.
KEPT = {"iw": 29 - 2, "ew": 6, "rcm": 6}
FIXTURE_DAY = date(2026, 4, 25)
NO_TARGETS = FixedTargetList(parameters=CURRENT_PARAMETERS, targets=())

# Real files, as of 2026-12-13. IW has no file ending on 2026-12-06 and RADARSAT none
# ending after 2026-12-10.
LISTING = {
    dataset_id("iw"): [
        "2026/04/iceberg_point_iw_mosaic_202604170930-202604240840.zip",
        "2026/04/iceberg_point_iw_mosaic_202604180922-202604250917.zip",
        "2026/04/iceberg_point_iw_mosaic_202604190906-202604260812.zip",
        "2026/12/iceberg_point_iw_mosaic_202611271008-202612041005.zip",
        "2026/12/iceberg_point_iw_mosaic_202611281001-202612050955.zip",
        "2026/12/iceberg_point_iw_mosaic_202612041001-202612110958.zip",
        "2026/12/iceberg_point_iw_mosaic_202612050951-202612120854.zip",
    ],
    dataset_id("ew"): [
        "2026/04/iceberg_point_ew_mosaic_202604200542-202604240420.zip",
        "2026/04/iceberg_point_ew_mosaic_202604210444-202604250415.zip",
        "2026/04/iceberg_point_ew_mosaic_202604220525-202604260453.zip",
        "2026/12/iceberg_point_ew_mosaic_202612011111-202612051043.zip",
        "2026/12/iceberg_point_ew_mosaic_202612080426-202612120355.zip",
    ],
    dataset_id("rcm"): [
        "2026/04/iceberg_point_rcmln_mosaic_202604200358-202604240327.zip",
        "2026/04/iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
        "2026/04/iceberg_point_rcmln_mosaic_202604220548-202604260432.zip",
        "2026/12/iceberg_point_rcmln_mosaic_202612010425-202612050228.zip",
        "2026/12/iceberg_point_rcmln_mosaic_202612060238-202612100206.zip",
    ],
}


@pytest.fixture()
def land(tmp_path) -> LandMask:
    return LandMask.open(write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)]))


@pytest.fixture()
def copernicus(monkeypatch) -> FakeCopernicus:
    return install(monkeypatch, FakeCopernicus(listing={k: list(v) for k, v in LISTING.items()}))


def _fetch(
    land: LandMask,
    feed: str,
    day: date = FIXTURE_DAY,
    ship_filter_km: float = 2.0,
    fixed_targets: FixedTargetList = NO_TARGETS,
) -> FetchedScan | None:
    return fetch_scan(
        ScanKey(feed=feed, scan_date=day),
        ship_filter_km=ship_filter_km,
        land_mask=land,
        fixed_targets=fixed_targets,
        login=LOGIN,
    )


def _rows(land: LandMask, feed: str, **kwargs) -> pd.DataFrame:
    fetched = _fetch(land, feed, **kwargs)
    assert fetched is not None
    return fetched.observations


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
    copernicus, land, feed, observed_at, name, lat, lon, length_m, area_m2
):
    df = _rows(land, feed)

    row = df[df["observed_at"] == observed_at].iloc[0]
    assert row["iceberg_name"] == name
    assert row["latitude"] == lat
    assert row["longitude"] == lon
    assert row["length_nm"] == pytest.approx(length_m / 1852)
    assert row["area_sqnm"] == pytest.approx(area_m2 / 1852**2)
    assert row["width_nm"] is None
    assert row["source"] == "copernicus"
    assert row["feed"] == feed


@pytest.mark.parametrize(
    ("feed", "file"),
    [
        ("iw", "iceberg_point_iw_mosaic_202604180922-202604250917.zip"),
        ("ew", "iceberg_point_ew_mosaic_202604210444-202604250415.zip"),
        ("rcm", "iceberg_point_rcmln_mosaic_202604210717-202604250231.zip"),
    ],
)
def test_fetches_only_the_file_ending_on_the_scan_date(copernicus, land, feed, file):
    fetched = _fetch(land, feed)

    assert fetched.files == (file,)
    assert copernicus.served == [file]
    assert len(fetched.observations) == KEPT[feed]


@pytest.mark.parametrize(
    ("feed", "day", "file"),
    [
        ("iw", date(2026, 12, 5), "iceberg_point_iw_mosaic_202611281001-202612050955.zip"),
        ("iw", date(2026, 12, 12), "iceberg_point_iw_mosaic_202612050951-202612120854.zip"),
        ("ew", date(2026, 12, 12), "iceberg_point_ew_mosaic_202612080426-202612120355.zip"),
        ("rcm", date(2026, 12, 10), "iceberg_point_rcmln_mosaic_202612060238-202612100206.zip"),
    ],
)
def test_picks_the_file_by_the_date_its_window_ends(copernicus, land, feed, day, file):
    assert _fetch(land, feed, day).files == (file,)


@pytest.mark.parametrize(("feed", "day"), [("iw", date(2026, 12, 6)), ("rcm", date(2026, 12, 12))])
def test_a_date_without_a_file_is_no_scan(copernicus, land, feed, day):
    assert _fetch(land, feed, day) is None
    assert copernicus.served == []


SAME_DAY = [
    "2026/12/iceberg_point_rcmln_mosaic_202612060238-202612100206.zip",
    "2026/12/iceberg_point_rcmln_mosaic_202612060239-202612100207.zip",
]


def test_two_files_ending_the_same_date_form_one_scan_of_both_files_detections(
    copernicus, land
):
    copernicus.listing[dataset_id("rcm")] = SAME_DAY
    # The second file holds other detections: the EW fixture's.
    copernicus.content["iceberg_point_rcmln_mosaic_202612060239-202612100207.zip"] = fixture("ew")

    fetched = _fetch(land, "rcm", date(2026, 12, 10))

    assert fetched.files == tuple(name.rsplit("/", 1)[1] for name in SAME_DAY)
    assert len(fetched.observations) == KEPT["rcm"] + KEPT["ew"]
    assert set(fetched.observations["feed"]) == {"rcm"}


def test_a_detection_two_files_of_one_scan_repeat_is_kept_once(copernicus, land):
    copernicus.listing[dataset_id("rcm")] = SAME_DAY

    fetched = _fetch(land, "rcm", date(2026, 12, 10))

    assert len(fetched.files) == 2
    assert len(fetched.observations) == KEPT["rcm"]


def test_observations_can_be_written_to_mongodb(copernicus, land):
    for feed in ("iw", "ew", "rcm"):
        observations = dataframe_to_observations(_rows(land, feed))

        assert len(observations) == KEPT[feed]
        assert {obs.feed for obs in observations} == {feed}
        for obs in observations:
            bson.encode(obs.model_dump())


@pytest.mark.parametrize(
    ("ship_filter_km", "kept"),
    [(2.0, KEPT["iw"]), (0.0, KEPT["iw"] + 1)],
)
def test_drops_detections_within_the_ship_filter_distance(copernicus, land, ship_filter_km, kept):
    df = _rows(land, "iw", ship_filter_km=ship_filter_km)

    assert len(df) == kept
    assert (SHIP_NAME in set(df["iceberg_name"])) == (kept == KEPT["iw"] + 1)
    assert "NA-20260425-47.9470N-47.4410W" in set(df["iceberg_name"])  # ais_chk 122.7 km


@pytest.mark.parametrize("island_in_mask", [True, False])
def test_drops_a_detection_whose_point_is_on_land(
    copernicus, tmp_path, caplog, island_in_mask
):
    polygons = [square(ISLAND_LAT, ISLAND_LON)] if island_in_mask else []
    land = LandMask.open(write_mask(tmp_path / "land.parquet", polygons))

    with caplog.at_level(logging.INFO):
        df = _rows(land, "iw")

    assert (ISLAND_DETECTION in set(df["iceberg_name"])) is not island_in_mask
    kept = KEPT["iw"] + (not island_in_mask)
    assert (
        f"Sentinel-1 IW iceberg_point_iw_mosaic_202604180922-202604250917.zip: {kept} "
        f"detections kept, 1 dropped as ships, {int(island_in_mask)} dropped as land, "
        "0 dropped as fixed targets"
    ) in caplog.text


@pytest.mark.parametrize(
    ("island_in_mask", "as_land", "as_fixed_target"), [(True, 1, 0), (False, 0, 1)]
)
def test_a_detection_on_land_and_at_a_fixed_target_is_dropped_once_as_land(
    copernicus, tmp_path, caplog, island_in_mask, as_land, as_fixed_target
):
    polygons = [square(ISLAND_LAT, ISLAND_LON)] if island_in_mask else []
    land = LandMask.open(write_mask(tmp_path / "land.parquet", polygons))
    at_island = FixedTargetList(
        parameters=CURRENT_PARAMETERS, targets=(target(ISLAND_LAT, ISLAND_LON),)
    )

    with caplog.at_level(logging.INFO):
        df = _rows(land, "iw", fixed_targets=at_island)

    assert ISLAND_DETECTION not in set(df["iceberg_name"])
    assert (
        f"Sentinel-1 IW iceberg_point_iw_mosaic_202604180922-202604250917.zip: {KEPT['iw']} "
        f"detections kept, 1 dropped as ships, {as_land} dropped as land, "
        f"{as_fixed_target} dropped as fixed targets"
    ) in caplog.text


def test_fails_when_a_detection_is_outside_the_land_mask(copernicus, tmp_path):
    arctic_only = LandMask.open(write_mask(tmp_path / "land.parquet", [], lat_min=60.0))

    with pytest.raises(LandMaskError):
        _fetch(arctic_only, "iw")


def test_fails_when_the_download_fails(copernicus, land):
    copernicus.failing.add("iceberg_point_iw_mosaic_202604180922-202604250917.zip")

    with pytest.raises(CopernicusFetchError, match="cmems_sat-si_arc_berg-point_nrt_iw_d"):
        _fetch(land, "iw")


def test_fails_when_a_file_cannot_be_read(copernicus, land):
    copernicus.corrupt.add("iceberg_point_iw_mosaic_202604180922-202604250917.zip")

    with pytest.raises(
        CopernicusFetchError, match="iceberg_point_iw_mosaic_202604180922-202604250917.zip"
    ):
        _fetch(land, "iw")


@pytest.mark.parametrize("login", [{"username": ""}, {"password": ""}])
def test_a_login_needs_both_parts(login):
    with pytest.raises(CopernicusFetchError, match="COPERNICUSMARINE_SERVICE_"):
        CopernicusLogin(**{"username": "user", "password": "secret", **login})


def test_a_login_prints_neither_part():
    login = CopernicusLogin("someone@example.org", "hunter2-secret")

    for printed in (repr(login), str(login), f"{login!r}"):
        assert "someone@example.org" not in printed
        assert "hunter2-secret" not in printed


def test_the_window_is_the_days_ending_today_oldest_first():
    assert lookback_dates(date(2026, 12, 14), 3) == [
        date(2026, 12, 12),
        date(2026, 12, 13),
        date(2026, 12, 14),
    ]
    assert lookback_dates(date(2026, 12, 14), 1) == [date(2026, 12, 14)]


def test_wants_each_feeds_unregistered_scans_oldest_first():
    window = [date(2026, 12, 13), date(2026, 12, 14)]
    registered = {ScanKey(feed="ew", scan_date=date(2026, 12, 13))}

    assert scans_to_fetch(window, registered) == [
        ScanKey(feed="iw", scan_date=date(2026, 12, 13)),
        ScanKey(feed="rcm", scan_date=date(2026, 12, 13)),
        ScanKey(feed="iw", scan_date=date(2026, 12, 14)),
        ScanKey(feed="ew", scan_date=date(2026, 12, 14)),
        ScanKey(feed="rcm", scan_date=date(2026, 12, 14)),
    ]
