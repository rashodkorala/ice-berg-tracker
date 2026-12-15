"""Reads + writes against `observations`, the one store of detections, and `scans`, the
registry of scans whose detections are all stored.

Copernicus detections carry no identity, so the API serves each one as an iceberg.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from pymongo import DeleteOne, UpdateOne

from app.db import observations_collection, scans_collection
from app.models import (
    FeedKey,
    Iceberg,
    IcebergListResponse,
    LatestObservation,
    Observation,
    Scan,
    ScanKey,
    midnight_utc,
)

logger = logging.getLogger(__name__)

# Atlas closed the connection during a single 221,024-operation bulk write, so writes
# go out in batches of this many operations.
WRITE_BATCH_OPS = 5_000

# The map shows one feed. Each feed reports a berg it sees as a detection of its own, so
# listing several would draw the same berg two or three times, a little apart. The map
# shows the other feeds once detections of one berg are merged across them.
MAP_FEED: FeedKey = "iw"

# Written only with $min and $max, so the order scans arrive in never matters.
_SCAN_INTERVAL = {"first_scan_date", "last_scan_date"}


async def ingest_scan(
    scan: ScanKey, files: Sequence[str], observations: list[Observation]
) -> Scan:
    """Store one scan's observations, then register the scan; returns its registry row.

    Observations are keyed on (iceberg_name, observed_at), so a detection that several
    scans list is one document whose first and last scan dates widen to take each of them
    in, and storing a scan again changes nothing. The registry row goes in only after
    every observation, so a run that stops partway leaves the scan unregistered, unseen
    by the API, and for the next run to store again.
    """
    written = await _upsert_observations(scan.scan_date, observations)
    registered = Scan(
        feed=scan.feed,
        scan_date=scan.scan_date,
        files=tuple(files),
        detections=len(observations),
        ingested_at=datetime.now(UTC),
    )
    await scans_collection().update_one(
        {"feed": scan.feed, "scan_date": scan.scan_date},
        {"$set": registered.model_dump()},
        upsert=True,
    )
    logger.info(
        "Registered the %s scan ending %s: %d detections, %d observations inserted or changed",
        scan.feed,
        scan.scan_date.date(),
        registered.detections,
        written,
    )
    return registered


async def _upsert_observations(scan_date: datetime, observations: list[Observation]) -> int:
    ops = [
        UpdateOne(
            {"iceberg_name": obs.iceberg_name, "observed_at": obs.observed_at},
            {
                "$set": obs.model_dump(exclude=_SCAN_INTERVAL),
                "$min": {"first_scan_date": scan_date},
                "$max": {"last_scan_date": scan_date},
            },
            upsert=True,
        )
        for obs in observations
    ]
    return await bulk_write(observations_collection(), ops)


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


async def registered_scans(since: date) -> set[ScanKey]:
    """The registered scans whose date is `since` or later."""
    cursor = scans_collection().find(
        {"scan_date": {"$gte": midnight_utc(since)}}, {"feed": 1, "scan_date": 1}
    )
    return {ScanKey(feed=doc["feed"], scan_date=doc["scan_date"]) async for doc in cursor}


async def newest_scan(feed: FeedKey) -> Scan | None:
    doc = await scans_collection().find_one({"feed": feed}, sort=[("scan_date", -1)])
    if doc is None:
        return None
    doc.pop("_id", None)
    return Scan.model_validate(doc)


async def list_icebergs(status: str | None = None) -> IcebergListResponse:
    """The icebergs of the map feed's newest registered scan, newest first, then by name.

    Detections carry no identity, so each stored detection is an iceberg, and all of them
    are "tracked": any other `status` lists nothing. Should a name repeat within the scan,
    its newest observation stands for it.
    """
    newest = await newest_scan(MAP_FEED)
    scan = newest.key if newest else None
    icebergs = await _icebergs_in(scan) if scan and status in (None, "", "tracked") else []
    return IcebergListResponse(count=len(icebergs), icebergs=icebergs, scan=scan)


def listed_in(scan: ScanKey) -> dict[str, Any]:
    """The MongoDB query for the observations `scan` lists: its feed's detections whose
    interval holds its date.

    While a newer scan is half stored, the rows it shares with this one already carry the
    newer last date and still match; the rows only it lists start after this date and do not.
    """
    return {
        "feed": scan.feed,
        "first_scan_date": {"$lte": scan.scan_date},
        "last_scan_date": {"$gte": scan.scan_date},
    }


async def _icebergs_in(scan: ScanKey) -> list[Iceberg]:
    cursor = observations_collection().find(listed_in(scan)).sort(
        # One satellite pass stamps every berg it sees with the same time, so the name
        # breaks ties and the list comes out in the same order on every request.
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
        ),
    )


def _doc_to_observation(doc: dict[str, Any]) -> Observation:
    doc.pop("_id", None)
    return Observation.model_validate(doc)
