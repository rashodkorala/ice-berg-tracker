"""One-off migration: tag observations stored before feeds existed as Sentinel-1 IW.

Usage:
    pnpm --filter api tag-iw-feed            # dry run: prints how many observations lack a feed
    pnpm --filter api tag-iw-feed --apply    # sets feed "iw" on them, then checks none is left

Until the seed fetched the EW and RCM feeds, every observation came from the IW feed, but
none says so. The API that reads `feed` rejects an observation without one, so run this
with --apply before deploying that API, and once more after, to catch anything the old
seed stored in between. The API and seed before it ignore the extra field.

It works out what is left from the database each time, so running it again after a run
that stopped partway finishes the job, and running it after that changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Any

from app.config import get_settings
from app.db import close_client, observations_collection
from app.logging_config import configure_logging
from app.models import FeedKey
from app.services.iceberg_service import WRITE_BATCH_OPS
from scripts.batched_update import update_in_batches

logger = logging.getLogger("tag_iw_feed")

UNTAGGED = {"feed": {"$exists": False}}
# The only feed the seed fetched before observations carried one.
LEGACY_FEED: FeedKey = "iw"


class TagIwFeedError(Exception):
    """The migration finished with observations still lacking a feed."""


async def tag_iw_feed(observations: Any, *, apply: bool) -> int:
    """Count the observations without a feed and, with `apply`, tag them as IW.

    Returns the count from before any change. Raises `TagIwFeedError` when some are left.
    """
    untagged = await observations.count_documents(UNTAGGED)
    logger.info("%d observations have no feed", untagged)
    if not untagged:
        logger.info("Nothing to do: every observation has a feed.")
        return untagged
    if not apply:
        logger.info('Dry run, nothing changed. Run with --apply to set feed "%s".', LEGACY_FEED)
        return untagged

    tagged = 0
    async for modified in update_in_batches(
        observations, UNTAGGED, {"$set": {"feed": LEGACY_FEED}}, batch_size=WRITE_BATCH_OPS
    ):
        tagged += modified
        logger.info('Set feed "%s" on %d of %d observations', LEGACY_FEED, tagged, untagged)

    left = await observations.count_documents(UNTAGGED)
    if left:
        raise TagIwFeedError(
            f"{left} observations still have no feed, perhaps stored by a seed that ran "
            "meanwhile. Run again."
        )
    return untagged


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tag observations without a feed as IW")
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
        await tag_iw_feed(observations_collection(), apply=args.apply)
        return 0
    except TagIwFeedError as exc:
        logger.error("Stopped: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
