"""Reads + writes against the `observations` collection, the one store of detections.

Copernicus detections carry no identity, so the API serves each one as an iceberg.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pymongo import DeleteOne, UpdateOne

from app.db import observations_collection
from app.models import FeedKey, Iceberg, LatestObservation, Observation

logger = logging.getLogger(__name__)

# Atlas closed the connection during a single 221,024-operation bulk write, so writes
# go out in batches of this many operations.
WRITE_BATCH_OPS = 5_000

# The map shows one feed. Each feed reports a berg it sees as a detection of its own, so
# listing several would draw the same berg two or three times, a little apart. The map
# shows the other feeds once detections of one berg are merged across them.
MAP_FEED: FeedKey = "iw"


async def upsert_observations(observations: list[Observation]) -> int:
    """Idempotently upsert observations; returns how many were inserted or changed.

    Observations are keyed on (iceberg_name, observed_at), so re-seeding the same
    satellite week doesn't create duplicates.
    """
    ops = [
        UpdateOne(
            {"iceberg_name": obs.iceberg_name, "observed_at": obs.observed_at},
            {"$set": obs.model_dump()},
            upsert=True,
        )
        for obs in observations
    ]
    written = await bulk_write(observations_collection(), ops)
    logger.info("Upsert complete: %d of %d observations inserted or changed", written, len(ops))
    return written


async def bulk_write(collection: Any, ops: Sequence[UpdateOne | DeleteOne]) -> int:
    """Run `ops` in batches; returns how many documents were inserted, changed or deleted."""
    written = 0
    for start in range(0, len(ops), WRITE_BATCH_OPS):
        result = await collection.bulk_write(ops[start : start + WRITE_BATCH_OPS], ordered=False)
        written += (
            (result.upserted_count or 0)
            + (result.modified_count or 0)
            + (result.deleted_count or 0)
        )
    return written


async def _latest_scan_week() -> datetime | None:
    doc = await observations_collection().find_one(
        {"feed": MAP_FEED, "scan_week": {"$ne": None}},
        {"scan_week": 1},
        sort=[("scan_week", -1)],
    )
    return doc["scan_week"] if doc else None


async def list_icebergs(status: str | None = None) -> list[Iceberg]:
    """Icebergs the map feed saw in its latest weekly scan, newest first, then by name.

    Detections carry no identity, so each stored detection is an iceberg, and all of them
    are "tracked": any other `status` lists nothing. Should a name repeat within the scan,
    its newest observation stands for it.
    """
    if status and status != "tracked":
        return []
    latest = await _latest_scan_week()
    if latest is None:
        return []
    # One satellite pass stamps every berg it sees with the same time, so the name breaks
    # ties and the list comes out in the same order on every request.
    cursor = observations_collection().find({"feed": MAP_FEED, "scan_week": latest}).sort(
        [("observed_at", -1), ("iceberg_name", 1)]
    )
    icebergs: dict[str, Iceberg] = {}
    async for doc in cursor:
        obs = _doc_to_observation(doc)
        icebergs.setdefault(obs.iceberg_name, _observation_to_iceberg(obs))
    return list(icebergs.values())


async def get_iceberg(name: str) -> Iceberg | None:
    doc = await observations_collection().find_one(
        {"iceberg_name": name}, sort=[("observed_at", -1)]
    )
    if doc is None:
        return None
    return _observation_to_iceberg(_doc_to_observation(doc))


async def get_observations(name: str) -> list[Observation]:
    cursor = observations_collection().find({"iceberg_name": name}).sort("observed_at", 1)
    results: list[Observation] = []
    async for doc in cursor:
        results.append(_doc_to_observation(doc))
    return results


async def count_observations() -> int:
    return await observations_collection().count_documents({})


def _observation_to_iceberg(obs: Observation) -> Iceberg:
    return Iceberg(
        name=obs.iceberg_name,
        status="tracked",
        latest_observation=LatestObservation(
            latitude=obs.latitude,
            longitude=obs.longitude,
            observed_at=obs.observed_at,
            area_sqnm=obs.area_sqnm,
            length_nm=obs.length_nm,
            width_nm=obs.width_nm,
            source=obs.source,
            feed=obs.feed,
            scan_week=obs.scan_week,
        ),
    )


def _doc_to_observation(doc: dict[str, Any]) -> Observation:
    doc.pop("_id", None)
    return Observation.model_validate(doc)
