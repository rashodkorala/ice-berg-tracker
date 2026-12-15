"""Remove the stored detections at listed fixed targets, and make the scan registry's counts
true again.

Usage:
    pnpm --filter api drop-fixed-target-detections            # dry run: prints the counts only
    pnpm --filter api drop-fixed-target-detections --apply    # deletes them, recounts scans

Checks every observation, of every feed, against the list at FIXED_TARGETS_PATH with the
same test the seed uses, and with --apply deletes every observation it flags. Then it sets
each registered scan's `detections` to the number of observations the scan lists, by the
query the API lists a scan with, wherever the two differ, so every registered scan rebuilds
to its registered count.

What to change is worked out from what the database holds, so running it again after a run
that stopped partway finishes the job, and running it after that changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from typing import get_args

from bson import ObjectId
from pymongo import DeleteOne, UpdateOne

from app.config import get_settings
from app.data.fixed_targets import FixedTargetList, FixedTargetsError
from app.db import close_client, observations_collection, scans_collection
from app.logging_config import configure_logging
from app.models import FeedKey, ScanKey
from app.services.iceberg_service import bulk_write, listed_in

logger = logging.getLogger("drop_fixed_target_detections")


@dataclass(frozen=True)
class Recount:
    """A registered scan whose `detections` differs from what it lists without the
    observations at fixed targets."""

    scan: ScanKey
    registered: int
    listed: int


@dataclass(frozen=True)
class Plan:
    """What the cleanup changes, read from the database."""

    # The observations at a fixed target, by feed.
    to_delete: dict[FeedKey, list[ObjectId]]
    recounts: list[Recount]

    @property
    def deleting(self) -> list[ObjectId]:
        return [obs_id for ids in self.to_delete.values() for obs_id in ids]


async def drop_fixed_target_detections(*, apply: bool) -> Plan:
    """Find the observations at fixed targets and the scans to recount and, with `apply`,
    delete and recount them. Raises `FixedTargetsError` when the list is missing or malformed.

    Returns what was left to do when it started.
    """
    path = get_settings().fixed_targets_path
    fixed_targets = FixedTargetList.load(path)
    plan = await read_plan(fixed_targets)
    logger.info(
        "At the %d fixed targets in %s: %d observations to delete (%s)",
        len(fixed_targets.targets),
        path,
        len(plan.deleting),
        ", ".join(f"{feed} {len(ids)}" for feed, ids in plan.to_delete.items()),
    )
    logger.info("%d registered scans to recount", len(plan.recounts))
    if not apply:
        logger.info("Dry run, nothing changed. Run with --apply to make these changes.")
        return plan

    deleted = await bulk_write(
        observations_collection(), [DeleteOne({"_id": obs_id}) for obs_id in plan.deleting]
    )
    recounted = await bulk_write(
        scans_collection(),
        [
            UpdateOne(
                {"feed": recount.scan.feed, "scan_date": recount.scan.scan_date},
                {"$set": {"detections": recount.listed}},
            )
            for recount in plan.recounts
        ],
    )
    logger.info("Deleted %d observations and recounted %d scans", deleted, recounted)
    return plan


async def read_plan(fixed_targets: FixedTargetList) -> Plan:
    to_delete = await _observations_at(fixed_targets)
    deleting = [obs_id for ids in to_delete.values() for obs_id in ids]
    recounts: list[Recount] = []
    async for doc in scans_collection().find(
        {}, {"feed": 1, "scan_date": 1, "detections": 1}
    ).sort([("feed", 1), ("scan_date", 1)]):
        scan = ScanKey(feed=doc["feed"], scan_date=doc["scan_date"])
        query = {**listed_in(scan), "_id": {"$nin": deleting}} if deleting else listed_in(scan)
        listed = await observations_collection().count_documents(query)
        if listed != doc["detections"]:
            recounts.append(Recount(scan=scan, registered=doc["detections"], listed=listed))
    return Plan(to_delete=to_delete, recounts=recounts)


async def _observations_at(fixed_targets: FixedTargetList) -> dict[FeedKey, list[ObjectId]]:
    ids: list[ObjectId] = []
    feeds: list[FeedKey] = []
    latitudes: list[float] = []
    longitudes: list[float] = []
    async for doc in observations_collection().find({}, {"feed": 1, "location.coordinates": 1}):
        longitude, latitude = doc["location"]["coordinates"]
        ids.append(doc["_id"])
        feeds.append(doc["feed"])
        latitudes.append(latitude)
        longitudes.append(longitude)
    near = fixed_targets.near_fixed_target(latitudes, longitudes)
    by_feed: dict[FeedKey, list[ObjectId]] = {feed: [] for feed in get_args(FeedKey)}
    for obs_id, feed, at_target in zip(ids, feeds, near, strict=True):
        if at_target:
            by_feed[feed].append(obs_id)
    return by_feed


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Remove stored detections at listed fixed targets and recount the scans"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Make the changes; without it, only count them."
    )
    # Like seed_db: drop the lone `--` that a package-manager wrapper may forward.
    return parser.parse_args([a for a in sys.argv[1:] if a != "--"])


async def run(args: argparse.Namespace) -> int:
    configure_logging(get_settings().log_level)
    try:
        await drop_fixed_target_detections(apply=args.apply)
        return 0
    except FixedTargetsError as exc:
        logger.error("Nothing changed: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
