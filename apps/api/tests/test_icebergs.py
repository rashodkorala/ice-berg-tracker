"""Detections are stored once, in `observations`, and served as icebergs from there.

The map lists the newest scan in the `scans` registry: the detections of its feed whose
first and last scan dates hold its date.

The database is the in-memory stand-in in tests/fake_mongo.py. The database address is one
nothing listens on, so a read or write that goes anywhere else fails.
"""
from __future__ import annotations

import copy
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
from app.models import Iceberg, IcebergListResponse, LatestObservation, Observation, ScanKey
from app.services import iceberg_service
from tests.fake_mongo import FakeCollection, FakeDatabase, use_fake_database

OLD_SCAN = datetime(2026, 12, 12, tzinfo=UTC)
LATEST_SCAN = datetime(2026, 12, 13, tzinfo=UTC)
NEWER_SCAN = datetime(2026, 12, 14, tzinfo=UTC)


def _stored(
    name: str,
    day: int,
    first: datetime | None,
    last: datetime | None,
    lat: float = 55.0,
    lon: float = -50.0,
    feed: str = "iw",
) -> dict[str, Any]:
    doc = {
        "_id": ObjectId(),
        "iceberg_name": name,
        "observed_at": datetime(2026, 12, day, 9, 17, tzinfo=UTC),
        "location": {"type": "Point", "coordinates": [lon, lat]},
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": feed,
    }
    if first is not None:
        doc |= {"first_scan_date": first, "last_scan_date": last}
    return doc


def _registered(scan_date: datetime, feed: str = "iw") -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "feed": feed,
        "scan_date": scan_date,
        "files": [f"iceberg_point_{feed}_mosaic_{scan_date:%Y%m%d}.zip"],
        "detections": 3,
        "ingested_at": scan_date.replace(hour=16),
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
        ),
    )


def _listing(scan: datetime, *docs: dict[str, Any]) -> IcebergListResponse:
    return IcebergListResponse(
        count=len(docs),
        icebergs=[_as_iceberg(doc) for doc in docs],
        scan=ScanKey(feed="iw", scan_date=scan),
    )


# A was listed only by the older scan: a newer pass replaced it. B is listed by both.
# C was detected twice in the latest scan; the newer one wins. LEGACY predates scans.
A_GONE = _stored("A", 9, OLD_SCAN, OLD_SCAN)
B_KEPT = _stored("B", 10, OLD_SCAN, LATEST_SCAN, lat=56.0)
C_EARLIER = _stored("C", 11, LATEST_SCAN, LATEST_SCAN, lat=57.0)
C_NEWEST = _stored("C", 12, LATEST_SCAN, LATEST_SCAN, lat=58.0)
LEGACY = _stored("LEGACY", 1, None, None)
STORED = [A_GONE, B_KEPT, C_EARLIER, C_NEWEST, LEGACY]
REGISTERED = [_registered(OLD_SCAN), _registered(LATEST_SCAN)]


@pytest.fixture()
def db(monkeypatch) -> FakeDatabase:
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:9")
    get_settings.cache_clear()
    yield use_fake_database(
        monkeypatch,
        FakeDatabase(
            {"observations": FakeCollection(STORED), "scans": FakeCollection(REGISTERED)}
        ),
    )
    get_settings.cache_clear()


async def test_lists_the_newest_registered_scan_newest_first_one_entry_per_iceberg(db):
    assert await iceberg_service.list_icebergs() == _listing(LATEST_SCAN, C_NEWEST, B_KEPT)


async def test_lists_icebergs_seen_at_the_same_moment_by_name(db):
    # One satellite pass stamps every berg it sees with the same time.
    same_pass = [_stored(name, 13, LATEST_SCAN, LATEST_SCAN) for name in ("Q", "E", "K")]
    db["observations"].docs.extend(same_pass)

    listed = [iceberg.name for iceberg in (await iceberg_service.list_icebergs()).icebergs]

    assert listed == ["E", "K", "Q", "C", "B"]


async def test_a_half_stored_newer_scan_leaves_the_previous_scan_whole(db, monkeypatch):
    # The newer scan lists B again and finds N. Its observations are written, then the
    # connection drops before its registry row.
    newer = dataframe_to_observations(
        pd.DataFrame([_row(B_KEPT), _row(_stored("N", 14, None, None, lat=59.0))])
    )
    monkeypatch.setattr(
        db["scans"], "update_one", AsyncMock(side_effect=ConnectionError("connection lost"))
    )

    with pytest.raises(ConnectionError):
        await iceberg_service.ingest_scan(
            ScanKey(feed="iw", scan_date=NEWER_SCAN), ["newer.zip"], newer
        )

    stored = {doc["iceberg_name"]: doc for doc in db["observations"].docs}
    assert stored["B"]["last_scan_date"] == NEWER_SCAN
    assert stored["N"]["first_scan_date"] == NEWER_SCAN
    assert await iceberg_service.list_icebergs() == _listing(LATEST_SCAN, C_NEWEST, B_KEPT)


async def test_the_map_lists_only_the_iw_feed(db):
    # RCM and EW detections of the same bergs are not merged with IW ones yet.
    db["scans"].docs.extend(
        [_registered(NEWER_SCAN, feed="rcm"), _registered(LATEST_SCAN, feed="ew")]
    )
    db["observations"].docs.extend(
        [
            _stored("RCM-NEWER-SCAN", 14, NEWER_SCAN, NEWER_SCAN, feed="rcm"),
            _stored("EW-LATEST-SCAN", 13, LATEST_SCAN, LATEST_SCAN, feed="ew"),
        ]
    )

    assert await iceberg_service.list_icebergs() == _listing(LATEST_SCAN, C_NEWEST, B_KEPT)


async def test_other_feeds_are_still_served_by_name(db):
    rcm = _stored("RCM", 14, NEWER_SCAN, NEWER_SCAN, feed="rcm")
    db["observations"].docs.append(rcm)

    assert await iceberg_service.get_iceberg("RCM") == _as_iceberg(rcm)
    assert [obs.feed for obs in await iceberg_service.get_observations("RCM")] == ["rcm"]


async def test_every_stored_detection_is_tracked(db):
    tracked = await iceberg_service.list_icebergs(status="tracked")
    assert [iceberg.name for iceberg in tracked.icebergs] == ["C", "B"]
    for status in ("grounded", "disintegrated"):
        assert (await iceberg_service.list_icebergs(status=status)).icebergs == []


@pytest.mark.parametrize(
    "observations",
    [[], STORED, [_stored("UNREGISTERED", 13, LATEST_SCAN, LATEST_SCAN)]],
    ids=["empty database", "observations only", "a scan stored but not registered"],
)
async def test_lists_nothing_and_names_no_scan_while_no_scan_is_registered(db, observations):
    db["observations"].docs = observations
    db["scans"].docs = []

    assert await iceberg_service.list_icebergs() == IcebergListResponse(
        count=0, icebergs=[], scan=None
    )


async def test_gets_an_iceberg_from_its_newest_observation(db):
    assert await iceberg_service.get_iceberg("C") == _as_iceberg(C_NEWEST)
    assert await iceberg_service.get_iceberg("A") == _as_iceberg(A_GONE)
    assert await iceberg_service.get_iceberg("LEGACY") == _as_iceberg(LEGACY)
    assert await iceberg_service.get_iceberg("nope") is None


async def test_counts_the_stored_detections(db):
    assert await iceberg_service.count_observations() == len(STORED)


def _row(doc: dict[str, Any]) -> dict[str, Any]:
    """The fetcher's row for the detection `doc` stores."""
    lon, lat = doc["location"]["coordinates"]
    return {
        "iceberg_name": doc["iceberg_name"],
        "observed_at": doc["observed_at"],
        "latitude": lat,
        "longitude": lon,
        "length_nm": doc["length_nm"],
        "width_nm": doc["width_nm"],
        "area_sqnm": doc["area_sqnm"],
        "source": doc["source"],
        "feed": doc["feed"],
    }


DETECTION = {
    "iceberg_name": "NA-20261212-55.0000N-50.0000W",
    "observed_at": datetime(2026, 12, 12, 9, 17, tzinfo=UTC),
    "latitude": 55.0,
    "longitude": -50.0,
    "length_nm": 0.4,
    "width_nm": 0.2,
    "area_sqnm": 0.07,
    "source": "copernicus",
    "feed": "iw",
    # Shapefile fields the seed reads but does not keep.
    "sigma0_hh": -3.2,
    "ship_dist_km": 14.0,
}


def _detections() -> list[Observation]:
    return dataframe_to_observations(pd.DataFrame([DETECTION]))


async def _ingest(scan_date: datetime) -> None:
    await iceberg_service.ingest_scan(
        ScanKey(feed="iw", scan_date=scan_date),
        [f"iceberg_point_iw_mosaic_{scan_date:%Y%m%d}.zip"],
        _detections(),
    )


async def test_ingest_stores_a_detection_with_only_its_own_fields_and_registers_the_scan(db):
    db["observations"].docs = []
    db["scans"].docs = []

    await _ingest(LATEST_SCAN)

    (stored,) = db["observations"].docs
    stored.pop("_id")
    assert stored == {
        "iceberg_name": DETECTION["iceberg_name"],
        "observed_at": DETECTION["observed_at"],
        "location": {"type": "Point", "coordinates": [-50.0, 55.0]},
        "length_nm": 0.4,
        "width_nm": 0.2,
        "area_sqnm": 0.07,
        "source": "copernicus",
        "feed": "iw",
        "first_scan_date": LATEST_SCAN,
        "last_scan_date": LATEST_SCAN,
    }
    registered = await iceberg_service.newest_scan("iw")
    assert registered.key == ScanKey(feed="iw", scan_date=LATEST_SCAN)
    assert registered.files == ("iceberg_point_iw_mosaic_20261213.zip",)
    assert registered.detections == 1
    assert registered.ingested_at is not None


@pytest.mark.parametrize(
    "order", [(OLD_SCAN, LATEST_SCAN), (LATEST_SCAN, OLD_SCAN)], ids=["in order", "reversed"]
)
async def test_a_detection_two_scans_list_is_one_document_spanning_both(db, order):
    db["observations"].docs = []
    db["scans"].docs = []

    for scan_date in order:
        await _ingest(scan_date)

    (stored,) = db["observations"].docs
    assert (stored["first_scan_date"], stored["last_scan_date"]) == (OLD_SCAN, LATEST_SCAN)
    assert {doc["scan_date"] for doc in db["scans"].docs} == {OLD_SCAN, LATEST_SCAN}

    after_first_pass = copy.deepcopy(db["observations"].docs)
    for scan_date in order:
        await _ingest(scan_date)
    assert db["observations"].docs == after_first_pass
    assert len(db["scans"].docs) == 2


def test_the_list_endpoint_names_its_scan(db, monkeypatch):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    db["observations"].docs = [B_KEPT]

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
                    "observed_at": "2026-12-10T09:17:00Z",
                    "area_sqnm": 0.07,
                    "length_nm": 0.4,
                    "width_nm": 0.2,
                    "source": "copernicus",
                    "feed": "iw",
                },
                "created_at": None,
                "updated_at": None,
            }
        ],
        "scan": {"feed": "iw", "scan_date": "2026-12-13T00:00:00Z"},
    }


def test_the_list_endpoint_names_no_scan_before_one_is_registered(db, monkeypatch):
    monkeypatch.setattr("app.main.ensure_indexes", AsyncMock(return_value=None))
    db["scans"].docs = []

    response = TestClient(create_app()).get("/api/icebergs")

    assert response.status_code == 200
    assert response.json() == {"count": 0, "icebergs": [], "scan": None}
