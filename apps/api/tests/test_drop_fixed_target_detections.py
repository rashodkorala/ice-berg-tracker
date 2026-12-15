"""The cleanup removes stored detections at listed fixed targets and recounts the scans,
offline.

The database is the in-memory stand-in in tests/fake_mongo.py.
"""
from __future__ import annotations

import argparse
import copy
from datetime import UTC, date, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from app.models import midnight_utc
from scripts import drop_fixed_target_detections
from scripts.drop_fixed_target_detections import drop_fixed_target_detections as run_cleanup
from tests.fake_mongo import FakeCollection, FakeDatabase, use_fake_database
from tests.fixed import moved, target, write_targets

ROCK = (49.9, -55.4)
SVALBARD_ROCK = (78.2, 15.4)
DAY_1 = date(2026, 12, 13)
DAY_2 = date(2026, 12, 14)


def _observation(feed: str, where: tuple[float, float], first: date, last: date) -> dict[str, Any]:
    lat, lon = where
    return {
        "_id": ObjectId(),
        "iceberg_name": f"NA-{feed}-{lat:.5f}-{lon:.5f}",
        "observed_at": datetime(2026, 12, 12, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [lon, lat]},
        "length_nm": 0.1,
        "width_nm": None,
        "area_sqnm": 0.01,
        "source": "copernicus",
        "feed": feed,
        "first_scan_date": midnight_utc(first),
        "last_scan_date": midnight_utc(last),
    }


IW_AT_ROCK = _observation("iw", moved(*ROCK, north_m=100), DAY_1, DAY_2)
IW_AT_SVALBARD_ROCK = _observation("iw", moved(*SVALBARD_ROCK, east_m=50), DAY_2, DAY_2)
EW_AT_SVALBARD_ROCK = _observation("ew", moved(*SVALBARD_ROCK, east_m=-100), DAY_2, DAY_2)
RCM_AT_ROCK = _observation("rcm", moved(*ROCK, north_m=-120), DAY_2, DAY_2)
AT_TARGETS = [IW_AT_ROCK, IW_AT_SVALBARD_ROCK, EW_AT_SVALBARD_ROCK, RCM_AT_ROCK]
ELSEWHERE = [
    _observation("iw", moved(*ROCK, east_m=200), DAY_1, DAY_2),
    _observation("iw", (55.0, -50.0), DAY_1, DAY_1),
    _observation("ew", (70.0, -20.0), DAY_2, DAY_2),
    _observation("rcm", moved(*SVALBARD_ROCK, north_m=-200), DAY_2, DAY_2),
]
OBSERVATIONS = [*AT_TARGETS, *ELSEWHERE]


def _scan(feed: str, day: date, detections: int) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "feed": feed,
        "scan_date": midnight_utc(day),
        "files": [],
        "detections": detections,
        "ingested_at": None,
    }


# As the seed registered them, before the cleanup.
SCANS = [
    _scan("iw", DAY_1, 3),
    _scan("iw", DAY_2, 3),
    _scan("ew", DAY_2, 2),
    _scan("rcm", DAY_2, 2),
]
AFTER = {("iw", DAY_1): 2, ("iw", DAY_2): 1, ("ew", DAY_2): 1, ("rcm", DAY_2): 1}


@pytest.fixture()
def db(monkeypatch, tmp_path) -> FakeDatabase:
    listed = [target(*ROCK), target(*SVALBARD_ROCK)]
    monkeypatch.setenv(
        "FIXED_TARGETS_PATH", str(write_targets(tmp_path / "fixed_targets.json", listed))
    )
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    monkeypatch.setattr(drop_fixed_target_detections, "configure_logging", lambda level: None)
    yield use_fake_database(
        monkeypatch,
        FakeDatabase(
            {"observations": FakeCollection(OBSERVATIONS), "scans": FakeCollection(SCANS)}
        ),
    )
    get_settings.cache_clear()


def _registered(db: FakeDatabase) -> dict[tuple[str, date], int]:
    return {(doc["feed"], doc["scan_date"].date()): doc["detections"] for doc in db["scans"].docs}


def _rebuilt(db: FakeDatabase) -> dict[tuple[str, date], int]:
    """Each registered scan's detections as the README defines them: the observations of its
    feed whose first and last scan dates hold its date."""
    return {
        (scan["feed"], scan["scan_date"].date()): sum(
            1
            for obs in db["observations"].docs
            if obs["feed"] == scan["feed"]
            and obs["first_scan_date"] <= scan["scan_date"] <= obs["last_scan_date"]
        )
        for scan in db["scans"].docs
    }


async def test_a_dry_run_reports_what_it_would_change_and_changes_nothing(db):
    before = copy.deepcopy(db.collections)

    plan = await run_cleanup(apply=False)

    assert plan.to_delete == {
        "iw": [IW_AT_ROCK["_id"], IW_AT_SVALBARD_ROCK["_id"]],
        "ew": [EW_AT_SVALBARD_ROCK["_id"]],
        "rcm": [RCM_AT_ROCK["_id"]],
    }
    assert {(r.scan.feed, r.scan.scan_date.date()): r.listed for r in plan.recounts} == AFTER
    assert db["observations"].docs == before["observations"].docs
    assert db["scans"].docs == before["scans"].docs


async def test_apply_deletes_every_feeds_detections_at_fixed_targets_and_recounts_the_scans(db):
    await run_cleanup(apply=True)

    assert db["observations"].docs == ELSEWHERE
    assert _registered(db) == AFTER
    assert _rebuilt(db) == _registered(db)


async def test_running_again_after_apply_changes_nothing(db):
    await run_cleanup(apply=True)
    after = copy.deepcopy(db.collections)

    plan = await run_cleanup(apply=True)

    assert plan.deleting == []
    assert plan.recounts == []
    assert db["observations"].docs == after["observations"].docs
    assert db["scans"].docs == after["scans"].docs


@pytest.mark.parametrize(
    "deleted_before", [AT_TARGETS[:2], AT_TARGETS], ids=["some deleted", "all deleted"]
)
async def test_finishes_a_run_that_stopped_before_recounting(db, deleted_before):
    for doc in deleted_before:
        db["observations"].docs.remove(doc)

    await run_cleanup(apply=True)

    assert db["observations"].docs == ELSEWHERE
    assert _registered(db) == AFTER
    assert _rebuilt(db) == _registered(db)


@pytest.mark.parametrize("content", [None, "{not json"], ids=["missing", "malformed"])
async def test_changes_nothing_without_a_valid_list(db, monkeypatch, tmp_path, content):
    path = tmp_path / "other.json"
    if content is not None:
        path.write_text(content)
    monkeypatch.setenv("FIXED_TARGETS_PATH", str(path))
    get_settings.cache_clear()
    before = copy.deepcopy(db.collections)

    assert await drop_fixed_target_detections.run(argparse.Namespace(apply=True)) == 1

    assert db["observations"].docs == before["observations"].docs
    assert db["scans"].docs == before["scans"].docs
