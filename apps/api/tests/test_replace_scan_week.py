"""The one-off migration from weekly `scan_week` to scan dates and a scan registry, offline.

The database is the in-memory stand-in in tests/fake_mongo.py.
"""
from __future__ import annotations

import argparse
import copy
import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from app.models import Scan, ScanKey
from app.services import iceberg_service
from scripts import replace_scan_week
from tests.fake_mongo import FakeCollection, FakeDatabase, use_fake_database

OLDER_WEEK = datetime(2026, 11, 28, tzinfo=UTC)
NEWER_WEEK = datetime(2026, 12, 5, tzinfo=UTC)


def _observation(name: str, feed: str, **scan: Any) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "iceberg_name": name,
        "observed_at": datetime(2026, 11, 27, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [-50.0, 55.0]},
        "length_nm": 0.4,
        "width_nm": None,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": feed,
        **scan,
    }


IW_OLDER = [_observation(f"IW-OLDER-{i}", "iw", scan_week=OLDER_WEEK) for i in range(3)]
IW_NEWER = [_observation(f"IW-NEWER-{i}", "iw", scan_week=NEWER_WEEK) for i in range(2)]
EW_NEWER = [_observation("EW-NEWER", "ew", scan_week=NEWER_WEEK)]
WEEKLY = [*IW_OLDER, *IW_NEWER, *EW_NEWER]
# Stored before scans were tracked: one with a null scan_week, one with none at all.
UNTRACKED = [_observation("NULL-WEEK", "iw", scan_week=None), _observation("NO-WEEK", "iw")]

NEW_INDEXES = ["observations.idx_feed_last_scan", "scans.uniq_feed_scan_date"]
WEEKLY_SCANS = [
    Scan(feed="iw", scan_date=OLDER_WEEK, files=(), detections=3, ingested_at=None),
    Scan(feed="ew", scan_date=NEWER_WEEK, files=(), detections=1, ingested_at=None),
    Scan(feed="iw", scan_date=NEWER_WEEK, files=(), detections=2, ingested_at=None),
]


@pytest.fixture()
def db(monkeypatch) -> FakeDatabase:
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    monkeypatch.setattr(replace_scan_week, "configure_logging", lambda level: None)
    # Smaller than a week's observations, so dating takes several batches.
    monkeypatch.setattr(replace_scan_week, "WRITE_BATCH_OPS", 2)
    yield use_fake_database(
        monkeypatch,
        FakeDatabase(
            {
                "observations": FakeCollection(
                    [*WEEKLY, *UNTRACKED], ["uniq_name_observed", "idx_scan_week"]
                ),
                "iceberg_photos": FakeCollection([], ["idx_berg_created"]),
            }
        ),
    )
    get_settings.cache_clear()


async def _run(*, drop_scan_week: bool = False, apply: bool) -> int:
    return await replace_scan_week.run(
        argparse.Namespace(drop_scan_week=drop_scan_week, apply=apply)
    )


def _snapshot(db: FakeDatabase) -> dict[str, Any]:
    # The fake makes a collection when one is read; MongoDB does not, so skip empty ones.
    return {
        name: (copy.deepcopy(c.docs), list(c.indexes))
        for name, c in db.collections.items()
        if c.docs or c.indexes != ["_id_"]
    }


def _registry(db: FakeDatabase) -> list[Scan]:
    return [Scan.model_validate(doc) for doc in db["scans"].docs]


def _by_name(db: FakeDatabase) -> dict[str, dict[str, Any]]:
    return {doc["iceberg_name"]: doc for doc in db["observations"].docs}


@pytest.mark.parametrize("drop_scan_week", [False, True], ids=["phase one", "phase two"])
async def test_a_dry_run_reports_both_phases_and_changes_nothing(db, caplog, drop_scan_week):
    before = _snapshot(db)

    with caplog.at_level(logging.INFO):
        assert await _run(drop_scan_week=drop_scan_week, apply=False) == 0
    plan = await replace_scan_week.read_plan(db)

    assert _snapshot(db) == before
    assert plan.missing_indexes == NEW_INDEXES
    assert plan.to_date == {OLDER_WEEK: 3, NEWER_WEEK: 3}
    assert plan.scans_to_register == WEEKLY_SCANS
    assert plan.untracked == 2
    assert plan.with_scan_week == len(WEEKLY) + 1
    assert plan.has_old_index
    for line in (
        "Phase one: create indexes: observations.idx_feed_last_scan, scans.uniq_feed_scan_date",
        "set first_scan_date and last_scan_date from scan_week on 6 observations",
        "Phase one: register 3 weekly scans",
        "iw scan ending 2026-11-28, 3 detections",
        "Left alone: 2 observations have neither scan_week nor scan dates",
        "Phase two: unset scan_week on 7 observations; drop the idx_scan_week index: yes",
        "Dry run, nothing changed",
    ):
        assert line in caplog.text


async def test_phase_one_dates_each_weekly_observation_and_registers_its_scan(db):
    assert await _run(apply=True) == 0

    stored = _by_name(db)
    for doc in WEEKLY:
        dated = stored[doc["iceberg_name"]]
        week = doc["scan_week"]
        assert dated == {**doc, "first_scan_date": week, "last_scan_date": week}
    for doc in UNTRACKED:
        assert stored[doc["iceberg_name"]] == doc
    assert _registry(db) == WEEKLY_SCANS
    assert "idx_feed_last_scan" in db["observations"].indexes
    assert "idx_scan_week" in db["observations"].indexes
    assert "uniq_feed_scan_date" in db["scans"].indexes


async def test_after_phase_one_the_new_api_lists_the_scan_the_old_one_did(db):
    await _run(apply=True)

    listed = await iceberg_service.list_icebergs()

    assert listed.scan == ScanKey(feed="iw", scan_date=NEWER_WEEK)
    assert {iceberg.name for iceberg in listed.icebergs} == {
        doc["iceberg_name"] for doc in IW_NEWER
    }


async def test_running_phase_one_again_changes_nothing(db, caplog):
    await _run(apply=True)
    after_first_run = _snapshot(db)

    with caplog.at_level(logging.INFO):
        assert await _run(apply=True) == 0

    assert _snapshot(db) == after_first_run
    assert "Nothing to do in phase one" in caplog.text


async def test_phase_one_finishes_a_run_that_stopped_partway(db):
    for doc in db["observations"].docs[:3]:
        doc |= {"first_scan_date": doc["scan_week"], "last_scan_date": doc["scan_week"]}

    assert await _run(apply=True) == 0

    for doc in WEEKLY:
        week = doc["scan_week"]
        assert _by_name(db)[doc["iceberg_name"]]["last_scan_date"] == week
    assert _registry(db) == WEEKLY_SCANS


# The daily seed's row for the IW file that ends on the newer week's Saturday.
DAILY = {
    "_id": ObjectId(),
    "feed": "iw",
    "scan_date": NEWER_WEEK,
    "files": ["iceberg_point_iw_mosaic_202611281001-202612050955.zip"],
    "detections": 2,
    "ingested_at": datetime(2026, 12, 5, 16, 4, tzinfo=UTC),
}


class _SeedRegistersMidRun(FakeCollection):
    """The daily seed registers its scan after the migration has read the registry."""

    async def bulk_write(self, ops, ordered: bool = True):
        if not self.docs:
            self.docs.append(copy.deepcopy(DAILY))
        return await super().bulk_write(ops, ordered)


@pytest.mark.parametrize(
    "scans",
    [FakeCollection([DAILY]), _SeedRegistersMidRun()],
    ids=["registered before the run", "registered during the run"],
)
async def test_phase_one_keeps_a_scan_the_daily_seed_registered(db, scans):
    db.collections["scans"] = scans

    assert await _run(apply=True) == 0

    (kept,) = [doc for doc in scans.docs if doc["scan_date"] == NEWER_WEEK and doc["feed"] == "iw"]
    assert kept == DAILY
    assert len(scans.docs) == len(WEEKLY_SCANS)


async def test_phase_two_unsets_scan_week_and_drops_its_index(db):
    await _run(apply=True)
    listed_before = await iceberg_service.list_icebergs()

    assert await _run(drop_scan_week=True, apply=True) == 0

    assert not any("scan_week" in doc for doc in db["observations"].docs)
    assert "idx_scan_week" not in db["observations"].indexes
    assert await iceberg_service.list_icebergs() == listed_before

    after_first_run = _snapshot(db)
    assert await _run(drop_scan_week=True, apply=True) == 0
    assert _snapshot(db) == after_first_run


async def test_phase_two_refuses_until_phase_one_is_done(db, caplog):
    before = _snapshot(db)

    with caplog.at_level(logging.ERROR):
        assert await _run(drop_scan_week=True, apply=True) == 1

    assert _snapshot(db) == before
    assert "Run it first" in caplog.text
