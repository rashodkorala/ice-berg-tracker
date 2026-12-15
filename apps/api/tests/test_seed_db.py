"""What the seed stores and registers, and that it fails loudly without hiding what it did.

The database is the in-memory stand-in in tests/fake_mongo.py and the toolbox download the
one in tests/fake_copernicus.py, which serves each feed's real 2026-04-25 mosaic fixture
under every file name it lists. So a detection is listed by every daily file of its feed.
"""
from __future__ import annotations

import argparse
import copy
import logging
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from bson import ObjectId

from app.config import get_settings
from app.data.copernicus_fetcher import FEED_BY_KEY
from app.models import Scan, ScanKey, midnight_utc
from scripts import seed_db
from tests.fake_copernicus import FakeCopernicus, dataset_id, install, write_empty_mosaic
from tests.fake_mongo import FakeCollection, FakeDatabase, use_fake_database
from tests.fixed import moved, target, write_targets
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

TODAY = date(2026, 12, 14)
YESTERDAY = date(2026, 12, 13)
# Rows each fixture keeps: the IW one also holds a ship and the island.
KEPT = {"iw": 29 - 2, "ew": 6, "rcm": 6}
FEEDS = ("iw", "ew", "rcm")
PREFIX = {
    "iw": "iceberg_point_iw_mosaic",
    "ew": "iceberg_point_ew_mosaic",
    "rcm": "iceberg_point_rcmln_mosaic",
}
# The first detection of each feed's fixture: name, latitude, longitude.
FIRST_DETECTION = {
    "iw": ("NA-20260425-47.9470N-47.4410W", 47.947049429937145, -47.440977130978645),
    "ew": ("NA-20260425-70.9047N-32.9695E", 70.90471974174581, 32.969515119339206),
    "rcm": ("NA-20260424-66.0844N-56.6729W", 66.08441122302416, -56.67291039205359),
}


def _file(feed: str, day: date) -> str:
    """A name in the form Copernicus gives a file whose window ends on `day`."""
    return f"{PREFIX[feed]}_{day:%Y%m}{day.day - 4:02d}0955-{day:%Y%m%d}0955.zip"


def _publish(copernicus: FakeCopernicus, feed: str, *days: date) -> None:
    copernicus.listing.setdefault(dataset_id(feed), []).extend(
        f"{day:%Y/%m}/{_file(feed, day)}" for day in days
    )


def _scan(feed: str, day: date) -> ScanKey:
    return ScanKey(feed=feed, scan_date=day)


@pytest.fixture()
def environment(monkeypatch, tmp_path):
    """Settings for a two-day window, a land mask holding the island and an empty fixed
    target list.

    The database address is one nothing listens on, so a write the fake misses fails.
    """
    land = write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)])
    no_targets = write_targets(tmp_path / "fixed_targets.json", [])
    for name, value in {
        "MONGODB_URI": "mongodb://127.0.0.1:9",
        "COPERNICUSMARINE_SERVICE_USERNAME": "user",
        "COPERNICUSMARINE_SERVICE_PASSWORD": "secret",
        "SCAN_LOOKBACK_DAYS": "2",
        "SHIP_FILTER_KM": "2.0",
        "LAND_MASK_PATH": str(land),
        "FIXED_TARGETS_PATH": str(no_targets),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(seed_db, "configure_logging", lambda level: None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def db(monkeypatch) -> FakeDatabase:
    return use_fake_database(monkeypatch, FakeDatabase({}))


@pytest.fixture()
def copernicus(monkeypatch) -> FakeCopernicus:
    """Every feed has published its files ending yesterday and today."""
    fake = install(monkeypatch, FakeCopernicus(listing={}))
    for feed in FEEDS:
        _publish(fake, feed, YESTERDAY, TODAY)
    return fake


async def _seed(*, wipe: bool = False) -> int:
    return await seed_db.seed(argparse.Namespace(wipe=wipe), today=TODAY)


def _registry(db: FakeDatabase) -> dict[ScanKey, Scan]:
    scans = [Scan.model_validate(doc) for doc in db["scans"].docs]
    return {scan.key: scan for scan in scans}


def _migrated_scan(feed: str, day: date) -> dict:
    return {
        "_id": ObjectId(),
        "feed": feed,
        "scan_date": midnight_utc(day),
        "files": [],
        "detections": 1,
        "ingested_at": None,
    }


def _stored_per_feed(db: FakeDatabase) -> dict[str, int]:
    return dict(Counter(doc["feed"] for doc in db["observations"].docs))


async def test_stores_and_registers_each_feeds_scans_in_the_window(environment, db, copernicus):
    assert await _seed() == 0

    registry = _registry(db)
    assert set(registry) == {_scan(feed, day) for feed in FEEDS for day in (YESTERDAY, TODAY)}
    for key, scan in registry.items():
        assert scan.files == (_file(key.feed, key.scan_date.date()),)
        assert scan.detections == KEPT[key.feed]
        assert scan.ingested_at is not None
    # Each detection is in both days' files, so it is one document spanning both scans.
    assert _stored_per_feed(db) == KEPT
    for doc in db["observations"].docs:
        assert (doc["first_scan_date"], doc["last_scan_date"]) == (
            midnight_utc(YESTERDAY),
            midnight_utc(TODAY),
        )
    assert ISLAND_DETECTION not in {doc["iceberg_name"] for doc in db["observations"].docs}
    assert set(db["scans"].indexes) == {"_id_", "uniq_feed_scan_date"}
    assert "idx_feed_last_scan" in db["observations"].indexes


async def test_does_not_download_a_registered_scan_again(environment, db, copernicus, caplog):
    db["scans"].docs.append(
        {
            "_id": ObjectId(),
            "feed": "iw",
            "scan_date": midnight_utc(YESTERDAY),
            "files": [_file("iw", YESTERDAY)],
            "detections": KEPT["iw"],
            "ingested_at": midnight_utc(YESTERDAY).replace(hour=16),
        }
    )

    assert await _seed() == 0
    assert _file("iw", YESTERDAY) not in copernicus.served
    assert len(copernicus.served) == 5

    served_before = list(copernicus.served)
    stored_before = copy.deepcopy(db["observations"].docs)
    with caplog.at_level(logging.INFO):
        assert await _seed() == 0
    assert copernicus.served == served_before
    assert db["observations"].docs == stored_before
    assert "Nothing new to store" in caplog.text


async def test_succeeds_while_todays_files_are_not_out_and_stores_them_on_a_later_run(
    environment, db, monkeypatch, caplog
):
    copernicus = install(monkeypatch, FakeCopernicus(listing={}))
    for feed in FEEDS:
        _publish(copernicus, feed, YESTERDAY)

    with caplog.at_level(logging.INFO):
        assert await _seed() == 0

    assert set(_registry(db)) == {_scan(feed, YESTERDAY) for feed in FEEDS}
    assert "Sentinel-1 IW scan ending 2026-12-14: no file yet" in caplog.text

    for feed in FEEDS:
        _publish(copernicus, feed, TODAY)
    copernicus.served.clear()

    assert await _seed() == 0
    assert set(_registry(db)) == {_scan(feed, day) for feed in FEEDS for day in (YESTERDAY, TODAY)}
    assert copernicus.served == [_file(feed, TODAY) for feed in FEEDS]


@pytest.mark.parametrize(
    ("registered_before", "named_as_newest"),
    [([date(2026, 12, 10)], "its newest is 2026-12-10"), ([], "its newest is none")],
    ids=["registered before the window", "never registered"],
)
async def test_exits_nonzero_after_storing_the_others_when_a_feed_has_no_scan_in_the_window(
    environment, db, monkeypatch, caplog, registered_before, named_as_newest
):
    # On 2026-12-14 RADARSAT's newest file ended on 2026-12-10.
    copernicus = install(monkeypatch, FakeCopernicus(listing={}))
    for feed in ("iw", "ew"):
        _publish(copernicus, feed, YESTERDAY, TODAY)
    _publish(copernicus, "rcm", date(2026, 12, 10))
    db["scans"].docs.extend(_migrated_scan("rcm", day) for day in registered_before)

    with caplog.at_level(logging.ERROR):
        assert await _seed() == 1

    assert {key for key in _registry(db) if key.feed != "rcm"} == {
        _scan(feed, day) for feed in ("iw", "ew") for day in (YESTERDAY, TODAY)
    }
    assert _stored_per_feed(db) == {"iw": KEPT["iw"], "ew": KEPT["ew"]}
    assert "RADARSAT Constellation" in caplog.text
    assert dataset_id("rcm") in caplog.text
    assert named_as_newest in caplog.text
    assert "Sentinel-1" not in caplog.text


@pytest.mark.parametrize("feed", FEEDS)
@pytest.mark.parametrize(("away_m", "stored"), [(100, False), (200, True)])
async def test_stores_no_detection_within_150_m_of_a_listed_fixed_target(
    environment, db, copernicus, monkeypatch, tmp_path, caplog, feed, away_m, stored
):
    name, lat, lon = FIRST_DETECTION[feed]
    rock = write_targets(tmp_path / "rock.json", [target(*moved(lat, lon, east_m=away_m))])
    _set(monkeypatch, "FIXED_TARGETS_PATH", str(rock))

    with caplog.at_level(logging.INFO):
        assert await _seed() == 0

    kept = KEPT[feed] - (not stored)
    assert (name in {doc["iceberg_name"] for doc in db["observations"].docs}) is stored
    assert _stored_per_feed(db) == {**KEPT, feed: kept}
    assert {_registry(db)[_scan(feed, day)].detections for day in (YESTERDAY, TODAY)} == {kept}
    file_lines = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith(f"{FEED_BY_KEY[feed].label} {PREFIX[feed]}_")
    ]
    assert len(file_lines) == 2
    for line in file_lines:
        assert line.endswith(f", {int(not stored)} dropped as fixed targets")


def _fail_download(copernicus: FakeCopernicus, monkeypatch, tmp_path: Path) -> None:
    copernicus.failing.add(_file("iw", TODAY))


def _fail_read(copernicus: FakeCopernicus, monkeypatch, tmp_path: Path) -> None:
    copernicus.corrupt.add(_file("iw", TODAY))


def _fail_land_mask(copernicus: FakeCopernicus, monkeypatch, tmp_path: Path) -> None:
    # A mask from 50N: the IW fixture's southernmost detection is at 46.9N, the others'
    # at 50.7N (RCM) and 55.7N (EW). So only IW scans fail.
    mask = write_mask(tmp_path / "from-50n.parquet", [square(ISLAND_LAT, ISLAND_LON)], lat_min=50)
    _set(monkeypatch, "LAND_MASK_PATH", str(mask))


@pytest.mark.parametrize(
    ("fail", "failed"),
    [
        (_fail_download, [_scan("iw", TODAY)]),
        (_fail_read, [_scan("iw", TODAY)]),
        (_fail_land_mask, [_scan("iw", YESTERDAY), _scan("iw", TODAY)]),
    ],
    ids=["download", "unreadable file", "detection outside the land mask"],
)
async def test_a_failed_scan_is_left_unregistered_and_the_others_are_stored(
    environment, db, copernicus, tmp_path, monkeypatch, caplog, fail, failed
):
    fail(copernicus, monkeypatch, tmp_path)

    with caplog.at_level(logging.ERROR):
        assert await _seed() == 1

    everything = {_scan(feed, day) for feed in FEEDS for day in (YESTERDAY, TODAY)}
    assert set(_registry(db)) == everything - set(failed)
    for scan in failed:
        assert f"Sentinel-1 IW scan ending {scan.scan_date.date()}: not registered" in caplog.text


async def test_registers_a_scan_with_no_detections_and_warns(
    environment, db, copernicus, tmp_path, caplog
):
    empty = write_empty_mosaic(tmp_path / "iceberg_point_ew_mosaic_000000000000-000000000000.zip")
    copernicus.content[_file("ew", TODAY)] = empty

    with caplog.at_level(logging.WARNING):
        assert await _seed() == 0

    assert _registry(db)[_scan("ew", TODAY)].detections == 0
    assert "Sentinel-1 EW scan ending 2026-12-14: no detections to store" in caplog.text
    # Nothing lists the EW detections today, so they end yesterday.
    for doc in db["observations"].docs:
        if doc["feed"] == "ew":
            assert doc["last_scan_date"] == midnight_utc(YESTERDAY)


async def test_wipe_drops_observations_and_scans_before_storing(environment, db, copernicus):
    db.collections.update(
        {
            "scans": FakeCollection([_migrated_scan("iw", date(2026, 11, 1))]),
            "observations": FakeCollection([{"_id": ObjectId(), "iceberg_name": "OLD"}]),
        }
    )

    assert await _seed(wipe=True) == 0

    assert _scan("iw", date(2026, 11, 1)) not in _registry(db)
    assert "OLD" not in {doc["iceberg_name"] for doc in db["observations"].docs}
    assert len(_registry(db)) == 6


def _set(monkeypatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("name", "value", "named"),
    [
        ("COPERNICUSMARINE_SERVICE_USERNAME", "", "COPERNICUSMARINE_SERVICE_USERNAME"),
        ("COPERNICUSMARINE_SERVICE_PASSWORD", "", "COPERNICUSMARINE_SERVICE_PASSWORD"),
        ("LAND_MASK_PATH", "/nowhere/missing.parquet", "missing.parquet"),
        ("FIXED_TARGETS_PATH", "/nowhere/fixed_targets.json", "fixed_targets.json"),
    ],
    ids=["no username", "no password", "no land mask", "no fixed target list"],
)
async def test_exits_nonzero_before_downloading_or_writing_without_its_inputs(
    environment, db, copernicus, monkeypatch, caplog, name, value, named
):
    _set(monkeypatch, name, value)

    with caplog.at_level(logging.ERROR):
        assert await _seed(wipe=True) == 1

    assert named in caplog.text
    assert copernicus.served == []
    assert db.collections == {}
