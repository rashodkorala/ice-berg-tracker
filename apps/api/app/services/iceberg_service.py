"""Reads + writes against the `icebergs` and `observations` collections."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from pymongo import UpdateOne

from app.db import icebergs_collection, observations_collection
from app.models import Iceberg, IcebergTrack, LatestObservation, Observation, TrackPoint

logger = logging.getLogger(__name__)

# Atlas closed the connection during a single 221,024-operation bulk write, so writes
# go out in batches of this many operations.
WRITE_BATCH_OPS = 5_000


async def upsert_observations(observations: list[Observation]) -> dict[str, int]:
    """Idempotently upsert observations + their parent iceberg records.

    Observations are keyed on (iceberg_name, observed_at) so re-seeding the
    same satellite week doesn't create duplicates. Iceberg records are keyed
    on `name` with a denormalized `latest_observation`.

    Returns counts: {"observations_upserted", "icebergs_upserted"}.
    """
    if not observations:
        return {"observations_upserted": 0, "icebergs_upserted": 0}

    obs_ops = [
        UpdateOne(
            {"iceberg_name": obs.iceberg_name, "observed_at": obs.observed_at},
            {"$set": _observation_to_doc(obs)},
            upsert=True,
        )
        for obs in observations
    ]
    obs_written = await _bulk_write(observations_collection(), obs_ops)

    latest_by_name: dict[str, Observation] = {}
    for obs in observations:
        current = latest_by_name.get(obs.iceberg_name)
        if current is None or obs.observed_at > current.observed_at:
            latest_by_name[obs.iceberg_name] = obs

    now = datetime.now(UTC)
    iceberg_ops = [
        UpdateOne(
            {"name": name},
            {
                "$set": {
                    "latest_observation": LatestObservation(
                        latitude=obs.latitude,
                        longitude=obs.longitude,
                        observed_at=obs.observed_at,
                        area_sqnm=obs.area_sqnm,
                        length_nm=obs.length_nm,
                        width_nm=obs.width_nm,
                        source=obs.source,
                        data_note=obs.data_note,
                        scan_week=obs.scan_week,
                    ).model_dump(),
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "name": name,
                    "status": "tracked",
                    "created_at": now,
                },
            },
            upsert=True,
        )
        for name, obs in latest_by_name.items()
    ]
    counts = {
        "observations_upserted": obs_written,
        "icebergs_upserted": await _bulk_write(icebergs_collection(), iceberg_ops),
    }
    logger.info("Upsert complete: %s", counts)
    return counts


async def _bulk_write(collection: Any, ops: list[UpdateOne]) -> int:
    """Run `ops` in batches; returns how many documents were inserted or changed."""
    written = 0
    for start in range(0, len(ops), WRITE_BATCH_OPS):
        result = await collection.bulk_write(ops[start : start + WRITE_BATCH_OPS], ordered=False)
        written += (result.upserted_count or 0) + (result.modified_count or 0)
    return written


async def _latest_scan_week() -> datetime | None:
    doc = await icebergs_collection().find_one(
        {"latest_observation.scan_week": {"$ne": None}},
        {"latest_observation.scan_week": 1},
        sort=[("latest_observation.scan_week", -1)],
    )
    return doc["latest_observation"]["scan_week"] if doc else None


async def list_icebergs(status: str | None = None) -> list[Iceberg]:
    """Icebergs seen in the latest weekly scan, newest first.

    Records stored before scans were tracked have no `scan_week`; while no record has
    one, every iceberg is returned.
    """
    query: dict[str, Any] = {}
    latest = await _latest_scan_week()
    if latest is not None:
        query["latest_observation.scan_week"] = latest
    if status:
        query["status"] = status
    cursor = icebergs_collection().find(query).sort("latest_observation.observed_at", -1)
    results: list[Iceberg] = []
    async for doc in cursor:
        results.append(_doc_to_iceberg(doc))
    return results


async def get_iceberg(name: str) -> Iceberg | None:
    doc = await icebergs_collection().find_one({"name": name})
    if doc is None:
        return None
    return _doc_to_iceberg(doc)


async def get_observations(name: str) -> list[Observation]:
    cursor = observations_collection().find({"iceberg_name": name}).sort("observed_at", 1)
    results: list[Observation] = []
    async for doc in cursor:
        results.append(_doc_to_observation(doc))
    return results


async def list_tracks(min_points: int = 2) -> list[IcebergTrack]:
    """Drift paths of the icebergs `list_icebergs` returns, if they have `min_points`."""
    names = [berg.name for berg in await list_icebergs()]
    pipeline = [
        {"$match": {"iceberg_name": {"$in": names}}},
        {"$sort": {"observed_at": 1}},
        {
            "$group": {
                "_id": "$iceberg_name",
                "points": {
                    "$push": {
                        "latitude": {"$arrayElemAt": ["$location.coordinates", 1]},
                        "longitude": {"$arrayElemAt": ["$location.coordinates", 0]},
                        "observed_at": "$observed_at",
                    }
                },
                "n": {"$sum": 1},
            }
        },
        {"$match": {"n": {"$gte": min_points}}},
        {"$sort": {"_id": 1}},
    ]
    cursor = observations_collection().aggregate(pipeline)
    tracks: list[IcebergTrack] = []
    async for doc in cursor:
        raw_points = doc["points"]
        tracks.append(
            IcebergTrack(
                iceberg_name=doc["_id"],
                points=[TrackPoint.model_validate(p) for p in raw_points],
            )
        )
    return tracks


async def count_icebergs() -> int:
    return await icebergs_collection().count_documents({})


def _observation_to_doc(obs: Observation) -> dict[str, Any]:
    doc = obs.model_dump()
    return doc


def _doc_to_iceberg(doc: dict[str, Any]) -> Iceberg:
    doc.pop("_id", None)
    return Iceberg.model_validate(doc)


def _doc_to_observation(doc: dict[str, Any]) -> Observation:
    doc.pop("_id", None)
    return Observation.model_validate(doc)
