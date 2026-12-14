"""One-off migration: replace each observation's weekly `scan_week` with the scan interval
and scan registry that daily ingest uses.

Usage:
    pnpm --filter api replace-scan-week                            # phase one, dry run
    pnpm --filter api replace-scan-week --apply                    # phase one
    pnpm --filter api replace-scan-week --drop-scan-week           # phase two, dry run
    pnpm --filter api replace-scan-week --drop-scan-week --apply   # phase two

Every run prints the work left in both phases, then does its own phase only with --apply.

Phase one leaves `scan_week` in place, so the API that reads it keeps serving. Against the
database MONGODB_DB names, it:

1. creates the indexes the new API uses that are missing;
2. sets `first_scan_date` and `last_scan_date` to `scan_week` on every observation that has
   a `scan_week` and neither date, a batch of documents at a time;
3. registers one scan per distinct (feed, scan_week) not registered yet, with no files, no
   ingest time and the count of its observations as its detections, after step 2, so a
   registered scan is complete.

Observations with neither `scan_week` nor the dates predate scans; they are counted and left
alone. Run phase one before deploying the API that lists the newest registered scan, and
once more after, to take in anything the old seed stored in between.

Phase two unsets `scan_week` everywhere and drops the `idx_scan_week` index. The API before
the change reads `scan_week`, so run it only once the new API is live. It refuses while
phase one has work left, which unsetting `scan_week` would lose.

Each run works out what is left from the database, so running it again after a run that
stopped partway finishes the job, and running it after that changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pymongo import UpdateOne

from app.config import get_settings
from app.db import INDEXES, OBSERVATIONS, SCANS, close_client, ensure_indexes, get_db
from app.logging_config import configure_logging
from app.models import Scan, ScanKey
from app.services.iceberg_service import WRITE_BATCH_OPS, bulk_write
from scripts.batched_update import update_in_batches

logger = logging.getLogger("replace_scan_week")

OLD_INDEX = "idx_scan_week"
WEEKLY = {"scan_week": {"$ne": None}}
# MongoDB matches null to a missing field too.
UNDATED = {"first_scan_date": None}
UNDATED_WEEKLY = {**WEEKLY, **UNDATED}


Phase = Literal["one", "two"]


class ReplaceScanWeekError(Exception):
    """The migration cannot run safely, or left work undone."""


@dataclass(frozen=True)
class Plan:
    """What is left to do, read from the database."""

    # Phase one.
    missing_indexes: list[str]
    # Observations with a scan_week and no scan dates, by scan_week.
    to_date: dict[datetime, int]
    scans_to_register: list[Scan]
    # Neither phase touches these.
    untracked: int
    # Phase two.
    with_scan_week: int
    has_old_index: bool

    def done(self, phase: Phase) -> bool:
        if phase == "one":
            return not (self.missing_indexes or self.to_date or self.scans_to_register)
        return not (self.with_scan_week or self.has_old_index)


async def read_plan(db: Any) -> Plan:
    observations = db[OBSERVATIONS]
    registered = {
        ScanKey(feed=doc["feed"], scan_date=doc["scan_date"])
        async for doc in db[SCANS].find({}, {"feed": 1, "scan_date": 1})
    }
    weekly_scans = [
        Scan(
            feed=group["_id"]["feed"],
            scan_date=group["_id"]["scan_week"],
            files=(),
            detections=group["count"],
            ingested_at=None,
        )
        async for group in observations.aggregate(_count_by(WEEKLY, "feed", "scan_week"))
    ]
    return Plan(
        missing_indexes=await _missing_indexes(db),
        to_date={
            group["_id"]["scan_week"]: group["count"]
            async for group in observations.aggregate(_count_by(UNDATED_WEEKLY, "scan_week"))
        },
        scans_to_register=sorted(
            (scan for scan in weekly_scans if scan.key not in registered),
            key=lambda scan: (scan.scan_date, scan.feed),
        ),
        untracked=await observations.count_documents({"scan_week": None, **UNDATED}),
        with_scan_week=await observations.count_documents({"scan_week": {"$exists": True}}),
        has_old_index=OLD_INDEX in await observations.index_information(),
    )


def _count_by(match: dict[str, Any], *fields: str) -> list[dict[str, Any]]:
    """A pipeline counting the documents `match` selects by the values of `fields`."""
    return [
        {"$match": match},
        {"$group": {"_id": {field: f"${field}" for field in fields}, "count": {"$sum": 1}}},
    ]


async def _missing_indexes(db: Any) -> list[str]:
    missing = []
    for collection, indexes in INDEXES.items():
        existing = await db[collection].index_information()
        missing += [
            f"{collection}.{index.document['name']}"
            for index in indexes
            if index.document["name"] not in existing
        ]
    return missing


async def replace_scan_week(db: Any, *, drop_scan_week: bool, apply: bool) -> Plan:
    """Report what is left and, with `apply`, do phase one, or phase two with
    `drop_scan_week`. Returns the plan from before any change.

    Raises `ReplaceScanWeekError`.
    """
    phase: Phase = "two" if drop_scan_week else "one"
    plan = await read_plan(db)
    _log_plan(plan)
    if plan.done(phase):
        logger.info("Nothing to do in phase %s.", phase)
        return plan
    if not apply:
        logger.info("Dry run, nothing changed. Run with --apply to do phase %s.", phase)
        return plan

    if phase == "two":
        await _phase_two(db, plan)
    else:
        await _phase_one(db, plan)

    logger.info("After the run:")
    after = await read_plan(db)
    _log_plan(after)
    if not after.done(phase):
        raise ReplaceScanWeekError(
            f"Phase {phase} left the work above undone, perhaps stored by a seed that ran "
            "meanwhile. Run again."
        )
    return plan


async def _phase_one(db: Any, plan: Plan) -> None:
    await ensure_indexes(db)

    dated = 0
    for week in sorted(plan.to_date):
        async for modified in update_in_batches(
            db[OBSERVATIONS],
            {**UNDATED, "scan_week": week},
            {"$set": {"first_scan_date": week, "last_scan_date": week}},
            batch_size=WRITE_BATCH_OPS,
        ):
            dated += modified
            logger.info("Dated %d of %d observations", dated, sum(plan.to_date.values()))

    # $setOnInsert, so a scan the daily seed has registered meanwhile keeps its own row.
    registered = await bulk_write(
        db[SCANS],
        [
            UpdateOne(
                {"feed": scan.feed, "scan_date": scan.scan_date},
                {"$setOnInsert": scan.model_dump()},
                upsert=True,
            )
            for scan in plan.scans_to_register
        ],
    )
    logger.info("Registered %d weekly scans", registered)


async def _phase_two(db: Any, plan: Plan) -> None:
    if not plan.done("one"):
        raise ReplaceScanWeekError(
            f"Phase one is not done ({sum(plan.to_date.values())} observations to date, "
            f"{len(plan.scans_to_register)} scans to register, missing indexes: "
            f"{plan.missing_indexes or 'none'}). Run it first: unsetting scan_week now would "
            "lose those scans."
        )
    unset = 0
    async for modified in update_in_batches(
        db[OBSERVATIONS],
        {"scan_week": {"$exists": True}},
        {"$unset": {"scan_week": ""}},
        batch_size=WRITE_BATCH_OPS,
    ):
        unset += modified
        logger.info("Unset scan_week on %d of %d observations", unset, plan.with_scan_week)
    if plan.has_old_index:
        await db[OBSERVATIONS].drop_index(OLD_INDEX)
        logger.info("Dropped the %s index", OLD_INDEX)


def _log_plan(plan: Plan) -> None:
    logger.info(
        "Phase one: create indexes: %s",
        ", ".join(plan.missing_indexes) or "none, all exist",
    )
    logger.info(
        "Phase one: set first_scan_date and last_scan_date from scan_week on %d observations",
        sum(plan.to_date.values()),
    )
    logger.info("Phase one: register %d weekly scans", len(plan.scans_to_register))
    for scan in plan.scans_to_register:
        logger.info(
            "  %s scan ending %s, %d detections",
            scan.feed,
            scan.scan_date.date(),
            scan.detections,
        )
    logger.info(
        "Left alone: %d observations have neither scan_week nor scan dates", plan.untracked
    )
    logger.info(
        "Phase two: unset scan_week on %d observations; drop the %s index: %s",
        plan.with_scan_week,
        OLD_INDEX,
        "yes" if plan.has_old_index else "no, already gone",
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Replace scan_week with scan dates and a scan registry"
    )
    parser.add_argument(
        "--drop-scan-week",
        action="store_true",
        help="Phase two: unset scan_week and drop its index. Only once the new API is live.",
    )
    parser.add_argument(
        "--apply", action="store_true", help="Make the changes; without it, only report them."
    )
    # Like seed_db: drop the lone `--` that a package-manager wrapper may forward.
    return parser.parse_args([a for a in sys.argv[1:] if a != "--"])


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Database: %s", settings.mongodb_db)
    try:
        await replace_scan_week(get_db(), drop_scan_week=args.drop_scan_week, apply=args.apply)
        return 0
    except ReplaceScanWeekError as exc:
        logger.error("Stopped: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
