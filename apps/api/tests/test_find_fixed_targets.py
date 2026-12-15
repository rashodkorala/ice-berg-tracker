"""The builder adds the fixed targets the stored IW detections show to the list file, offline.

The database is the in-memory stand-in in tests/fake_mongo.py, made read-only.
"""
from __future__ import annotations

import argparse
import copy
import logging
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from app.data.fixed_targets import FixedTargetList
from scripts import find_fixed_targets
from scripts.find_fixed_targets import build_list
from tests.fake_mongo import FakeCollection, FakeDatabase, use_fake_database
from tests.fixed import A_YEAR_OF_DAYS, detections_around, moved, target, write_targets

# Listed, and the database no longer holds its detections.
GONE = (47.62, -52.71)
# Listed, and the database shows a site 100 m from it.
LISTED = (49.9, -55.4)
SEEN_AGAIN = moved(*LISTED, north_m=100)
# Not listed: one site the database shows in IW, and one only EW sees.
NEW = (60.3, -64.6)
EW_ONLY = (70.1, -52.2)


def _observations(feed: str, where: tuple[float, float]) -> list[dict[str, Any]]:
    return [
        {
            "_id": ObjectId(),
            "iceberg_name": f"{feed}-{lat:.5f}-{lon:.5f}-{seen:%Y%m%d}",
            "observed_at": seen,
            "location": {"type": "Point", "coordinates": [lon, lat]},
            "feed": feed,
        }
        for lat, lon, seen in detections_around(*where, days=A_YEAR_OF_DAYS)
    ]


OBSERVATIONS = [
    *_observations("iw", SEEN_AGAIN),
    *_observations("iw", NEW),
    *_observations("ew", EW_ONLY),
]


class ReadOnlyCollection(FakeCollection):
    """A collection that fails any write."""

    async def bulk_write(self, ops, ordered=True):
        raise AssertionError("the builder wrote to the database")

    async def update_many(self, filter, update):
        raise AssertionError("the builder wrote to the database")

    async def create_indexes(self, indexes):
        raise AssertionError("the builder wrote to the database")


@pytest.fixture()
def list_file(monkeypatch, tmp_path):
    path = write_targets(tmp_path / "fixed_targets.json", [target(*GONE), target(*LISTED)])
    monkeypatch.setenv("FIXED_TARGETS_PATH", str(path))
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    monkeypatch.setattr(find_fixed_targets, "configure_logging", lambda level: None)
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


@pytest.fixture()
def db(monkeypatch) -> FakeDatabase:
    return use_fake_database(
        monkeypatch, FakeDatabase({"observations": ReadOnlyCollection(OBSERVATIONS)})
    )


def _positions(targets) -> list[tuple[float, float]]:
    return [(t.latitude, t.longitude) for t in targets]


async def test_write_keeps_the_listed_targets_and_adds_only_new_iw_sites(list_file, db):
    await build_list(write=True)

    written = FixedTargetList.load(list_file).targets
    assert written[:2] == (target(*GONE), target(*LISTED))
    assert _positions(written[2:]) == [pytest.approx(NEW, abs=1e-5)]
    assert written[2].days_seen == len(A_YEAR_OF_DAYS)


async def test_a_dry_run_reports_the_merge_and_writes_nothing(list_file, db, caplog):
    before = list_file.read_bytes()

    with caplog.at_level(logging.INFO):
        merged = await build_list(write=False)

    assert "2 targets listed" in caplog.text
    assert "the iw detections show 2 targets, 1 of them not listed yet" in caplog.text
    assert _positions(merged.targets) == [GONE, LISTED, pytest.approx(NEW, abs=1e-5)]
    assert list_file.read_bytes() == before
    assert [path.name for path in list_file.parent.iterdir()] == [list_file.name]


async def test_running_again_after_write_adds_nothing(list_file, db):
    await build_list(write=True)
    written = list_file.read_bytes()

    merged = await build_list(write=True)

    assert len(merged.targets) == 3
    assert list_file.read_bytes() == written


async def test_reads_the_database_without_changing_it(list_file, db):
    before = copy.deepcopy(db.collections)

    await build_list(write=True)

    assert db.collections.keys() == before.keys()
    assert db["observations"].docs == before["observations"].docs


@pytest.mark.parametrize("content", [None, "{not json"], ids=["missing", "malformed"])
async def test_writes_nothing_without_a_valid_list(list_file, db, content):
    if content is None:
        list_file.unlink()
    else:
        list_file.write_text(content)

    assert await find_fixed_targets.run(argparse.Namespace(write=True)) == 1

    if content is None:
        assert not list_file.exists()
    else:
        assert list_file.read_text() == content

