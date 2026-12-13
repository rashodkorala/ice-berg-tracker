"""Fetch Copernicus Marine iceberg detections and upsert them into MongoDB.

Usage:
    pnpm --filter api seed                     # incremental - adds new observations
    pnpm --filter api seed:wipe                # wipe + reseed (recommended)
    pnpm --filter api exec … --wipe            # uv inserts `--`; we strip stray `--`

    uv runs as `python -m scripts.seed_db -- --wipe`; the lone `--` is stripped so
    argparse receives only `--wipe`.

Exits non-zero, before touching the database, when the land mask (LAND_MASK_PATH) is
missing or does not cover a detection, or when the fetch fails or yields no rows.

Exits non-zero after writing when a feed delivered no file for any of the weeks: the
other feeds' detections are stored, and the run still shows as failed.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from app.config import get_settings
from app.data.copernicus_fetcher import CopernicusFetchError, fetch_observations
from app.data.land_mask import LandMask, LandMaskError
from app.data.parser import dataframe_to_observations
from app.db import close_client, ensure_indexes, observations_collection
from app.logging_config import configure_logging
from app.services.iceberg_service import count_observations, upsert_observations

logger = logging.getLogger("seed_db")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed MongoDB with iceberg data")
    parser.add_argument(
        "--wipe",
        action="store_true",
        help="Drop `observations` before inserting (clean slate).",
    )
    # uv run ... script -- ... forwards args after a `--` separator; Python still
    # receives that lone `--`, which argparse rejects unless we drop it.
    filtered = [a for a in sys.argv[1:] if a != "--"]
    return parser.parse_args(filtered)


async def seed(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting seed run (weeks=%d, wipe=%s)", settings.iceberg_weeks, args.wipe)

    try:
        fetched = fetch_observations(
            weeks=settings.iceberg_weeks,
            ship_filter_km=settings.ship_filter_km,
            land_mask=LandMask.open(settings.land_mask_path),
            username=settings.copernicusmarine_service_username,
            password=settings.copernicusmarine_service_password,
        )
    except (CopernicusFetchError, LandMaskError) as exc:
        logger.error("Fetch failed, nothing written: %s", exc)
        return 1

    observations = dataframe_to_observations(fetched.observations)
    if not observations:
        logger.error("Fetch returned no valid observations, nothing written.")
        return 1

    try:
        if args.wipe:
            logger.warning("--wipe: dropping the `observations` collection")
            await observations_collection().drop()

        await ensure_indexes()
        written = await upsert_observations(observations)
        total = await count_observations()
        logger.info(
            "Seed complete: %d observations inserted or changed, %d total in DB", written, total
        )
        for feed in fetched.missing_feeds:
            logger.error(
                "%s (%s) delivered no mosaic for any of the last %d Saturdays; "
                "the other feeds were written.",
                feed.label,
                feed.dataset_id,
                settings.iceberg_weeks,
            )
        return 1 if fetched.missing_feeds else 0
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(seed(_parse_args())))


if __name__ == "__main__":
    main()
