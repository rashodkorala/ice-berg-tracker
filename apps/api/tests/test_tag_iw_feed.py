"""The one-off migration tags observations stored before feeds existed, offline.

The collection is the in-memory stand-in in tests/fake_mongo.py.
"""
from __future__ import annotations

import argparse
import copy
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from scripts import tag_iw_feed
from tests.fake_mongo import FakeCollection


def _observation(day: int, **extra: Any) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "iceberg_name": f"NA-202604{day:02d}-55.0000N-50.0000W",
        "observed_at": datetime(2026, 4, day, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [-50.0, 55.0]},
        "length_nm": 0.4,
        "width_nm": None,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "scan_week": datetime(2026, 4, 25, tzinfo=UTC),
        **extra,
    }


UNTAGGED = [_observation(day) for day in range(1, 8)]
# Stored by the new seed, which tags every observation itself.
EW = _observation(20, feed="ew")


@pytest.fixture()
def observations(monkeypatch) -> FakeCollection:
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    collection = FakeCollection([*UNTAGGED, EW])
    monkeypatch.setattr(tag_iw_feed, "observations_collection", lambda: collection)
    monkeypatch.setattr(tag_iw_feed, "configure_logging", lambda level: None)
    # Smaller than the collection, so tagging takes several batches.
    monkeypatch.setattr(tag_iw_feed, "WRITE_BATCH_OPS", 3)
    yield collection
    get_settings.cache_clear()


def _tagged_as_iw(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**doc, "feed": "iw"} for doc in docs]


async def test_a_dry_run_counts_the_untagged_and_changes_nothing(observations):
    before = copy.deepcopy(observations.docs)

    assert await tag_iw_feed.tag_iw_feed(observations, apply=False) == len(UNTAGGED)
    assert await tag_iw_feed.run(argparse.Namespace(apply=False)) == 0

    assert observations.docs == before


async def test_apply_tags_every_untagged_observation_as_iw(observations):
    assert await tag_iw_feed.run(argparse.Namespace(apply=True)) == 0

    assert observations.docs == [*_tagged_as_iw(UNTAGGED), EW]


async def test_running_again_after_apply_changes_nothing(observations):
    await tag_iw_feed.tag_iw_feed(observations, apply=True)
    after_first_run = copy.deepcopy(observations.docs)

    assert await tag_iw_feed.tag_iw_feed(observations, apply=True) == 0
    assert observations.docs == after_first_run


async def test_finishes_a_run_that_stopped_partway(observations):
    observations.docs = [*_tagged_as_iw(UNTAGGED[:4]), *UNTAGGED[4:], EW]

    assert await tag_iw_feed.tag_iw_feed(observations, apply=True) == 3
    assert observations.docs == [*_tagged_as_iw(UNTAGGED), EW]


class _OldSeedStoresMidRun(FakeCollection):
    """The old seed stores an untagged observation behind the migration's position.

    ObjectIds from two machines need not rise together, so a new document can sort
    before one the migration has already passed.
    """

    stored_late = False

    async def update_many(self, filter: dict[str, Any], update: dict[str, Any]):
        result = await super().update_many(filter, update)
        if not self.stored_late:
            self.docs.append(_observation(24, _id=ObjectId("000000000000000000000001")))
            self.stored_late = True
        return result


async def test_exits_nonzero_when_an_observation_is_still_untagged_and_a_rerun_finishes(
    observations, monkeypatch
):
    collection = _OldSeedStoresMidRun(UNTAGGED)
    monkeypatch.setattr(tag_iw_feed, "observations_collection", lambda: collection)

    assert await tag_iw_feed.run(argparse.Namespace(apply=True)) == 1
    assert await collection.count_documents({"feed": {"$exists": False}}) == 1

    assert await tag_iw_feed.run(argparse.Namespace(apply=True)) == 0
    assert await collection.count_documents({"feed": {"$exists": False}}) == 0
