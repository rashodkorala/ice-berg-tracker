"""The cleanup script removes stored detections on land, offline.

The collection is replaced by the in-memory stand-in in tests/fake_mongo.py.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.config import get_settings
from scripts import drop_land_detections
from scripts.drop_land_detections import drop_land_detections as run_cleanup
from tests.fake_mongo import FakeCollection
from tests.land import ISLAND_LAT, ISLAND_LON, square, write_mask

WATER = (55.0, -50.0)
ISLAND = (ISLAND_LAT, ISLAND_LON)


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
    }


A_LAND = _observation("A", 24, ISLAND)
B_LAND = _observation("B", 24, ISLAND)
C_WATER = _observation("C", 24, WATER)
D_WATER = _observation("D", 20, WATER)
OBSERVATIONS = [A_LAND, B_LAND, C_WATER, D_WATER]
ON_LAND = {A_LAND["_id"], B_LAND["_id"]}


@pytest.fixture()
def observations(monkeypatch, tmp_path) -> FakeCollection:
    land = write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)])
    monkeypatch.setenv("LAND_MASK_PATH", str(land))
    # Nothing listens here, so anything the fake misses fails instead of reaching a database.
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    collection = FakeCollection(OBSERVATIONS)
    monkeypatch.setattr(drop_land_detections, "observations_collection", lambda: collection)
    monkeypatch.setattr(drop_land_detections, "configure_logging", lambda level: None)
    yield collection
    get_settings.cache_clear()


async def test_a_dry_run_finds_the_observations_on_land_and_writes_nothing(observations):
    assert set(await run_cleanup(apply=False)) == ON_LAND
    assert observations.docs == OBSERVATIONS


async def test_apply_deletes_the_observations_on_land(observations):
    await run_cleanup(apply=True)

    assert observations.docs == [C_WATER, D_WATER]


async def test_running_again_after_apply_finds_nothing(observations):
    await run_cleanup(apply=True)

    assert await run_cleanup(apply=True) == []
    assert observations.docs == [C_WATER, D_WATER]


async def test_finishes_a_run_that_stopped_partway(observations):
    observations.docs.remove(A_LAND)

    await run_cleanup(apply=True)

    assert observations.docs == [C_WATER, D_WATER]


async def test_changes_nothing_without_a_land_mask(observations, monkeypatch, tmp_path):
    monkeypatch.setenv("LAND_MASK_PATH", str(tmp_path / "missing.parquet"))
    get_settings.cache_clear()

    assert await drop_land_detections.run(argparse.Namespace(apply=True)) == 1
    assert observations.docs == OBSERVATIONS


async def test_changes_nothing_when_a_detection_is_outside_the_land_mask(
    observations, monkeypatch, tmp_path
):
    arctic = write_mask(tmp_path / "arctic.parquet", [], lat_min=60.0)
    monkeypatch.setenv("LAND_MASK_PATH", str(arctic))
    get_settings.cache_clear()

    assert await drop_land_detections.run(argparse.Namespace(apply=True)) == 1
    assert observations.docs == OBSERVATIONS
