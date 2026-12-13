"""The one-off migration removes what the API no longer stores, offline.

The database is the in-memory stand-in in tests/fake_mongo.py.
"""
from __future__ import annotations

import argparse
import copy
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from scripts import slim_database
from scripts.slim_database import SlimPlan
from tests.fake_mongo import FakeCollection, FakeDatabase

OBSERVATION_INDEXES = ["uniq_name_observed", "geo_location", "idx_scan_week"]


def _observation(day: int) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "iceberg_name": f"NA-202604{day:02d}-55.0000N-50.0000W",
        "observed_at": datetime(2026, 4, day, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [-50.0, 55.0]},
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "scan_week": datetime(2026, 4, 25, tzinfo=UTC),
    }


SLIM_OBSERVATIONS = [_observation(day) for day in range(1, 8)]
OLD_OBSERVATIONS = [{**obs, "raw_data": {"sigma0_hh": -3.2}} for obs in SLIM_OBSERVATIONS]
OLD_ICEBERGS = [{"_id": ObjectId(), "name": obs["iceberg_name"]} for obs in SLIM_OBSERVATIONS]


def _old_database() -> FakeDatabase:
    return FakeDatabase(
        {
            "observations": FakeCollection(OLD_OBSERVATIONS, OBSERVATION_INDEXES),
            "icebergs": FakeCollection(OLD_ICEBERGS, ["uniq_name"]),
            "iceberg_photos": FakeCollection([], ["idx_berg_created"]),
        }
    )


def _snapshot(db: FakeDatabase) -> dict[str, Any]:
    return {
        name: (copy.deepcopy(c.docs), list(c.indexes)) for name, c in db.collections.items()
    }


@pytest.fixture()
def db(monkeypatch) -> FakeDatabase:
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    database = _old_database()
    monkeypatch.setattr(slim_database, "get_db", lambda: database)
    monkeypatch.setattr(slim_database, "configure_logging", lambda level: None)
    # Smaller than the collection, so the removal takes several batches.
    monkeypatch.setattr(slim_database, "WRITE_BATCH_OPS", 3)
    yield database
    get_settings.cache_clear()


async def test_a_dry_run_reports_the_work_and_changes_nothing(db):
    before = _snapshot(db)

    plan = await slim_database.slim_database(db, apply=False)

    assert plan == SlimPlan(
        observations_with_raw_data=len(OLD_OBSERVATIONS),
        has_old_index=True,
        has_old_collection=True,
    )
    assert _snapshot(db) == before


async def test_apply_leaves_only_what_the_api_stores(db):
    before = (await db.command("dbstats"))["dataSize"]

    assert await slim_database.run(argparse.Namespace(apply=True)) == 0

    assert db["observations"].docs == SLIM_OBSERVATIONS
    assert db["observations"].indexes == ["_id_", "uniq_name_observed", "idx_scan_week"]
    assert sorted(await db.list_collection_names()) == ["iceberg_photos", "observations"]
    assert (await db.command("dbstats"))["dataSize"] < before


async def test_running_again_after_apply_changes_nothing(db):
    await slim_database.slim_database(db, apply=True)
    after_first_run = _snapshot(db)

    plan = await slim_database.slim_database(db, apply=True)

    assert plan.done
    assert _snapshot(db) == after_first_run


async def test_finishes_a_run_that_stopped_partway(db):
    observations = db["observations"]
    observations.docs = SLIM_OBSERVATIONS[:4] + OLD_OBSERVATIONS[4:]
    observations.indexes.remove("geo_location")

    plan = await slim_database.slim_database(db, apply=True)

    assert plan == SlimPlan(
        observations_with_raw_data=3, has_old_index=False, has_old_collection=True
    )
    assert observations.docs == SLIM_OBSERVATIONS
    assert "icebergs" not in await db.list_collection_names()


async def test_refuses_to_apply_before_the_new_api_has_started(db):
    db["observations"].indexes.remove("idx_scan_week")
    before = _snapshot(db)

    assert await slim_database.run(argparse.Namespace(apply=True)) == 1
    assert _snapshot(db) == before
