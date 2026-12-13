"""The cleanup script removes stored detections on land, offline.

The collections are replaced by an in-memory stand-in that applies the script's
DeleteOne and UpdateOne operations the way MongoDB would.
"""
from __future__ import annotations

import argparse
import copy
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from bson import ObjectId
from pymongo import DeleteOne, UpdateOne

from app.config import get_settings
from app.models import LatestObservation, Observation
from scripts import drop_land_detections
from scripts.drop_land_detections import drop_land_detections as run_cleanup
from tests.land import ISLAND_LAT, ISLAND_LON, square, write_mask

WATER = (55.0, -50.0)
ISLAND = (ISLAND_LAT, ISLAND_LON)


class FakeCollection:
    """The parts of a Motor collection the script uses, over documents held in memory."""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = copy.deepcopy(docs)

    def find(self, filter: dict[str, Any], projection: dict[str, Any] | None = None):
        async def cursor():
            for doc in [d for d in self.docs if _matches(d, filter)]:
                yield copy.deepcopy(doc)

        return cursor()

    async def bulk_write(self, ops: list[UpdateOne | DeleteOne], ordered: bool = True):
        deleted = modified = 0
        for op in ops:
            # pymongo keeps an operation's filter and update in these attributes.
            found = next((d for d in self.docs if _matches(d, op._filter)), None)
            if found is None:
                continue
            if isinstance(op, DeleteOne):
                self.docs.remove(found)
                deleted += 1
            else:
                found.update(op._doc["$set"])
                modified += 1
        return SimpleNamespace(deleted_count=deleted, modified_count=modified, upserted_count=0)


def _matches(doc: dict[str, Any], filter: dict[str, Any]) -> bool:
    for key, wanted in filter.items():
        if isinstance(wanted, dict):
            if doc.get(key) not in wanted["$in"]:
                return False
        elif doc.get(key) != wanted:
            return False
    return True


def _observation(name: str, day: int, where: tuple[float, float]) -> dict[str, Any]:
    lat, lon = where
    return {
        "_id": ObjectId(),
        "iceberg_name": name,
        "observed_at": datetime(2026, 4, day, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [lon, lat]},
        "length_nm": 0.4,
        "width_nm": None,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "scan_week": datetime(2026, 4, 25, tzinfo=UTC),
        "raw_data": {"note": "stored by the seed"},
    }


def _iceberg(latest: dict[str, Any]) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "name": latest["iceberg_name"],
        "status": "tracked",
        "latest_observation": _latest(latest),
        "created_at": datetime(2026, 4, 26, tzinfo=UTC),
        "updated_at": datetime(2026, 4, 26, tzinfo=UTC),
    }


def _latest(observation: dict[str, Any]) -> dict[str, Any]:
    obs = Observation.model_validate(observation)
    return LatestObservation(
        latitude=obs.latitude,
        longitude=obs.longitude,
        observed_at=obs.observed_at,
        area_sqnm=obs.area_sqnm,
        length_nm=obs.length_nm,
        width_nm=obs.width_nm,
        source=obs.source,
        scan_week=obs.scan_week,
    ).model_dump()


# Names come from a detection's date and position, so in practice an iceberg has one
# observation; B and D have two to show what happens when some are in water.
A_LAND = _observation("A", 24, ISLAND)
B_LAND_NEWEST = _observation("B", 24, ISLAND)
B_WATER = _observation("B", 18, WATER)
C_WATER = _observation("C", 24, WATER)
D_LAND = _observation("D", 10, ISLAND)
D_WATER_NEWEST = _observation("D", 20, WATER)
OBSERVATIONS = [A_LAND, B_LAND_NEWEST, B_WATER, C_WATER, D_LAND, D_WATER_NEWEST]
ICEBERGS = [_iceberg(obs) for obs in (A_LAND, B_LAND_NEWEST, C_WATER, D_WATER_NEWEST)]


@pytest.fixture()
def database(monkeypatch, tmp_path) -> SimpleNamespace:
    land = write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)])
    monkeypatch.setenv("LAND_MASK_PATH", str(land))
    # Nothing listens here, so anything the fakes miss fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    db = SimpleNamespace(
        observations=FakeCollection(OBSERVATIONS), icebergs=FakeCollection(ICEBERGS)
    )
    monkeypatch.setattr(drop_land_detections, "observations_collection", lambda: db.observations)
    monkeypatch.setattr(drop_land_detections, "icebergs_collection", lambda: db.icebergs)
    monkeypatch.setattr(drop_land_detections, "configure_logging", lambda level: None)
    yield db
    get_settings.cache_clear()


async def test_a_dry_run_counts_the_changes_and_writes_nothing(database):
    cleanup = await run_cleanup(apply=False)

    assert sorted(cleanup.observations_on_land) == sorted(
        obs["_id"] for obs in (A_LAND, B_LAND_NEWEST, D_LAND)
    )
    assert cleanup.icebergs_to_delete == ["A"]
    assert cleanup.icebergs_to_repoint == {"B": B_WATER["_id"]}
    assert database.observations.docs == OBSERVATIONS
    assert database.icebergs.docs == ICEBERGS


async def test_apply_deletes_land_and_points_icebergs_at_their_newest_water(database):
    await run_cleanup(apply=True)

    remaining = {obs["_id"] for obs in database.observations.docs}
    assert remaining == {obs["_id"] for obs in (B_WATER, C_WATER, D_WATER_NEWEST)}
    icebergs = {iceberg["name"]: iceberg for iceberg in database.icebergs.docs}
    assert sorted(icebergs) == ["B", "C", "D"]
    assert icebergs["B"]["latest_observation"] == _latest(B_WATER)
    assert icebergs["C"] == ICEBERGS[2]
    assert icebergs["D"] == ICEBERGS[3]


async def test_running_again_after_apply_finds_nothing(database):
    await run_cleanup(apply=True)

    cleanup = await run_cleanup(apply=False)

    assert cleanup == drop_land_detections.Cleanup([], [], {})


async def test_finishes_a_run_that_stopped_after_deleting_the_observations(database):
    land_ids = {obs["_id"] for obs in (A_LAND, B_LAND_NEWEST, D_LAND)}
    database.observations.docs = [d for d in database.observations.docs if d["_id"] not in land_ids]

    await run_cleanup(apply=True)

    icebergs = {iceberg["name"]: iceberg for iceberg in database.icebergs.docs}
    assert sorted(icebergs) == ["B", "C", "D"]
    assert icebergs["B"]["latest_observation"] == _latest(B_WATER)


async def test_changes_nothing_without_a_land_mask(database, monkeypatch, tmp_path):
    monkeypatch.setenv("LAND_MASK_PATH", str(tmp_path / "missing.parquet"))
    get_settings.cache_clear()

    assert await drop_land_detections.run(argparse.Namespace(apply=True)) == 1
    assert database.observations.docs == OBSERVATIONS
    assert database.icebergs.docs == ICEBERGS
