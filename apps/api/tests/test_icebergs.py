"""Detections are stored once, in `observations`, and served as icebergs from there.

The collection is the in-memory stand-in in tests/fake_mongo.py. The database address is one
nothing listens on, so a read or write that goes anywhere else fails.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pandas as pd
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.config import get_settings
from app.data.parser import dataframe_to_observations
from app.main import create_app
from app.models import Iceberg, LatestObservation
from app.services import iceberg_service
from tests.fake_mongo import FakeCollection

OLD_SCAN = datetime(2026, 4, 18, tzinfo=UTC)
LATEST_SCAN = datetime(2026, 4, 25, tzinfo=UTC)


def _stored(
    name: str,
    day: int,
    scan_week: datetime | None,
    lat: float = 55.0,
    lon: float = -50.0,
    feed: str = "iw",
) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "iceberg_name": name,
        "observed_at": datetime(2026, 4, day, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [lon, lat]},
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": feed,
        "scan_week": scan_week,
    }


def _as_iceberg(doc: dict[str, Any]) -> Iceberg:
    """What the API promises for an iceberg whose newest observation is `doc`."""
    lon, lat = doc["location"]["coordinates"]
    return Iceberg(
        name=doc["iceberg_name"],
        status="tracked",
        latest_observation=LatestObservation(
            latitude=lat,
            longitude=lon,
            observed_at=doc["observed_at"],
            area_sqnm=doc["area_sqnm"],
            length_nm=doc["length_nm"],
            width_nm=doc["width_nm"],
            source=doc["source"],
            feed=doc["feed"],
            scan_week=doc["scan_week"],
        ),
    )


# A is only in the older scan. C was detected twice in the latest scan; the newer one wins.
# LEGACY predates scan tracking.
A_OLD = _stored("A", 15, OLD_SCAN)
B_LATEST = _stored("B", 20, LATEST_SCAN, lat=56.0)
C_LATEST_EARLIER = _stored("C", 21, LATEST_SCAN, lat=57.0)
C_LATEST_NEWEST = _stored("C", 22, LATEST_SCAN, lat=58.0)
LEGACY = _stored("LEGACY", 1, None)
STORED = [A_OLD, B_LATEST, C_LATEST_EARLIER, C_LATEST_NEWEST, LEGACY]


@pytest.fixture()
def observations(monkeypatch) -> FakeCollection:
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    collection = FakeCollection(STORED)
    monkeypatch.setattr(iceberg_service, "observations_collection", lambda: collection)
    yield collection
    get_settings.cache_clear()


async def test_lists_the_latest_scan_newest_first_one_entry_per_iceberg(observations):
    assert await iceberg_service.list_icebergs() == [
        _as_iceberg(C_LATEST_NEWEST),
        _as_iceberg(B_LATEST),
    ]


async def test_lists_icebergs_seen_at_the_same_moment_by_name(observations):
    # One satellite pass stamps every berg it sees with the same time.
    same_pass = [_stored(name, 23, LATEST_SCAN) for name in ("Q", "E", "K")]
    observations.docs.extend(same_pass)
    listed = [iceberg.name for iceberg in await iceberg_service.list_icebergs()]
    assert listed == ["E", "K", "Q", "C", "B"]


async def test_the_map_lists_only_the_iw_feed(observations):
    # RCM and EW detections of the same bergs are not merged with IW ones yet.
    newer_scan = datetime(2026, 5, 2, tzinfo=UTC)
    observations.docs.extend(
        [
            _stored("RCM-NEWER-SCAN", 29, newer_scan, feed="rcm"),
            _stored("EW-LATEST-SCAN", 24, LATEST_SCAN, feed="ew"),
            _stored("RCM-LATEST-SCAN", 23, LATEST_SCAN, feed="rcm"),
        ]
    )

    listed = [iceberg.name for iceberg in await iceberg_service.list_icebergs()]

    assert listed == ["C", "B"]


async def test_other_feeds_are_still_served_by_name(observations):
    rcm = _stored("RCM", 29, datetime(2026, 5, 2, tzinfo=UTC), feed="rcm")
    observations.docs.append(rcm)

    assert await iceberg_service.get_iceberg("RCM") == _as_iceberg(rcm)
    assert [obs.feed for obs in await iceberg_service.get_observations("RCM")] == ["rcm"]


async def test_every_stored_detection_is_tracked(observations):
    tracked = await iceberg_service.list_icebergs(status="tracked")
    assert [iceberg.name for iceberg in tracked] == ["C", "B"]
    assert await iceberg_service.list_icebergs(status="grounded") == []
    assert await iceberg_service.list_icebergs(status="disintegrated") == []


async def test_lists_nothing_from_an_empty_database(observations):
    observations.docs = []
    assert await iceberg_service.list_icebergs() == []


async def test_lists_nothing_while_no_detection_belongs_to_a_scan(observations):
    observations.docs = [LEGACY]
    assert await iceberg_service.list_icebergs() == []


async def test_gets_an_iceberg_from_its_newest_observation(observations):
    assert await iceberg_service.get_iceberg("C") == _as_iceberg(C_LATEST_NEWEST)
    assert await iceberg_service.get_iceberg("A") == _as_iceberg(A_OLD)
    assert await iceberg_service.get_iceberg("nope") is None


async def test_counts_the_stored_detections(observations):
    assert await iceberg_service.count_observations() == len(STORED)


async def test_upsert_stores_each_detection_once_with_only_its_own_fields(observations):
    observations.docs = []
    row = {
        "iceberg_name": "NA-20260424-55.0000N-50.0000W",
        "observed_at": datetime(2026, 4, 24, 9, 17, tzinfo=UTC),
        "latitude": 55.0,
        "longitude": -50.0,
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": "iw",
        "scan_week": LATEST_SCAN.date(),
        # Shapefile fields the seed reads but does not keep.
        "sigma0_hh": -3.2,
        "ship_dist_km": 14.0,
    }
    detections = dataframe_to_observations(pd.DataFrame([row]))

    assert await iceberg_service.upsert_observations(detections) == 1
    assert await iceberg_service.upsert_observations(detections) == 0

    (stored,) = observations.docs
    stored.pop("_id")
    assert stored == {
        "iceberg_name": row["iceberg_name"],
        "observed_at": row["observed_at"],
        "location": {"type": "Point", "coordinates": [-50.0, 55.0]},
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": "iw",
        "scan_week": LATEST_SCAN,
    }


def test_the_list_endpoint_keeps_its_wire_shape(observations, monkeypatch):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    observations.docs = [B_LATEST]

    response = TestClient(create_app()).get("/api/icebergs")

    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "icebergs": [
            {
                "name": "B",
                "status": "tracked",
                "source_glacier": None,
                "original_calving_date": None,
                "latest_observation": {
                    "latitude": 56.0,
                    "longitude": -50.0,
                    "observed_at": "2026-04-20T09:17:00Z",
                    "area_sqnm": 0.07,
                    "length_nm": 0.4,
                    "width_nm": 0.2,
                    "source": "copernicus",
                    "feed": "iw",
                    "scan_week": "2026-04-25T00:00:00Z",
                },
                "created_at": None,
                "updated_at": None,
            }
        ],
    }
