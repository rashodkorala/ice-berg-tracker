"""One-off migration: shrink a database stored before `observations` became the one store.

Usage:
    pnpm --filter api slim-database            # dry run: prints what it would do and the size
    pnpm --filter api slim-database --apply    # does it, then prints the size again

Deploy the API that serves icebergs from `observations` first: the API before it reads
the `icebergs` collection this drops. --apply refuses to run until the deployed API has
created its idx_scan_week index on `observations`.

With --apply it, against the database MONGODB_DB names:

1. removes raw_data from every observation that has it, a batch of documents at a time;
2. drops the `geo_location` index on `observations`;
3. drops the `icebergs` collection.

Each step is worked out from what the database holds, so running it again after a run that
stopped partway finishes the job, and running it after that changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.db import close_client, get_db
from app.logging_config import configure_logging
from app.services.iceberg_service import WRITE_BATCH_OPS

logger = logging.getLogger("slim_database")

OLD_INDEX = "geo_location"
OLD_COLLECTION = "icebergs"
# Created by ensure_indexes in the API that no longer reads `icebergs`.
NEW_INDEX = "idx_scan_week"
MIB = 1024 * 1024


class SlimDatabaseError(Exception):
    """The migration cannot run safely against this database."""


@dataclass(frozen=True)
class SlimPlan:
    observations_with_raw_data: int
    has_old_index: bool
    has_old_collection: bool

    @property
    def done(self) -> bool:
        return not (
            self.observations_with_raw_data or self.has_old_index or self.has_old_collection
        )


async def read_plan(db: Any) -> SlimPlan:
    observations = db["observations"]
    return SlimPlan(
        observations_with_raw_data=await observations.count_documents(
            {"raw_data": {"$exists": True}}
        ),
        has_old_index=OLD_INDEX in await observations.index_information(),
        has_old_collection=OLD_COLLECTION in await db.list_collection_names(),
    )


async def slim_database(db: Any, *, apply: bool) -> SlimPlan:
    """Work out what is left to remove and, with `apply`, remove it.

    Returns the plan as it stood before any change. Raises `SlimDatabaseError`.
    """
    plan = await read_plan(db)
    await _log_size(db, "now")
    logger.info(
        "To do: remove raw_data from %d observations; drop the %s index: %s; "
        "drop the %s collection: %s",
        plan.observations_with_raw_data,
        OLD_INDEX,
        "yes" if plan.has_old_index else "no, already gone",
        OLD_COLLECTION,
        "yes" if plan.has_old_collection else "no, already gone",
    )
    if plan.done:
        logger.info("Nothing to do: the database is already slim.")
        return plan
    if not apply:
        logger.info("Dry run, nothing changed. Run with --apply to make these changes.")
        return plan

    if NEW_INDEX not in await db["observations"].index_information():
        raise SlimDatabaseError(
            f"observations has no {NEW_INDEX} index, so the API that serves icebergs from "
            "observations has not started against this database. Deploy it first."
        )
    if plan.observations_with_raw_data:
        await _unset_raw_data(db["observations"], plan.observations_with_raw_data)
    if plan.has_old_index:
        await db["observations"].drop_index(OLD_INDEX)
        logger.info("Dropped the %s index", OLD_INDEX)
    if plan.has_old_collection:
        await db.drop_collection(OLD_COLLECTION)
        logger.info("Dropped the %s collection", OLD_COLLECTION)

    after = await read_plan(db)
    await _log_size(db, "after")
    if not after.done:
        raise SlimDatabaseError(f"Something was left after the run: {after}")
    return plan


async def _unset_raw_data(observations: Any, total: int) -> None:
    # Atlas closed the connection on one 221,024-operation bulk write, so this walks the
    # collection in _id order and updates one bounded batch of documents at a time.
    removed = 0
    after_id = None
    while True:
        query: dict[str, Any] = {"raw_data": {"$exists": True}}
        if after_id is not None:
            query["_id"] = {"$gt": after_id}
        cursor = observations.find(query, {"_id": 1}).sort("_id", 1).limit(WRITE_BATCH_OPS)
        ids = [doc["_id"] async for doc in cursor]
        if not ids:
            return
        result = await observations.update_many(
            {"_id": {"$in": ids}}, {"$unset": {"raw_data": ""}}
        )
        removed += result.modified_count
        after_id = ids[-1]
        logger.info("Removed raw_data from %d of %d observations", removed, total)


async def _log_size(db: Any, when: str) -> None:
    stats = await db.command("dbstats")
    data, indexes = stats["dataSize"], stats["indexSize"]
    logger.info(
        "Database size %s: data %.1f MiB + indexes %.1f MiB = %.1f MiB",
        when,
        data / MIB,
        indexes / MIB,
        (data + indexes) / MIB,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Remove data the API no longer stores")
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
        await slim_database(get_db(), apply=args.apply)
        return 0
    except SlimDatabaseError as exc:
        logger.error("Stopped: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
