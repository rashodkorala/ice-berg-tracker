"""Fetch Copernicus Marine iceberg detections and upsert them into MongoDB.

Usage:
    pnpm --filter api seed                     # incremental - adds new observations
    pnpm --filter api seed:wipe                # wipe + reseed (recommended)
    pnpm --filter api exec … --wipe            # uv inserts `--`; we strip stray `--`

    uv runs as `python -m scripts.seed_db -- --wipe`; the lone `--` is stripped so
    argparse receives only `--wipe`.

Exits non-zero, before touching the database, when the land mask (LAND_MASK_PATH) is
missing or does not cover a detection, or when the fetch fails or yields no rows.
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
from app.db import close_client, ensure_indexes, icebergs_collection, observations_collection
from app.logging_config import configure_logging
from app.services.iceberg_service import count_icebergs, upsert_observations

logger = logging.getLogger("seed_db")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed MongoDB with iceberg data")
    parser.add_argument(
        "--wipe",
        action="store_true",
        help="Drop `icebergs` and `observations` before inserting (clean slate).",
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
        df = fetch_observations(
            weeks=settings.iceberg_weeks,
            ship_filter_km=settings.ship_filter_km,
            land_mask=LandMask.open(settings.land_mask_path),
            username=settings.copernicusmarine_service_username,
            password=settings.copernicusmarine_service_password,
        )
    except (CopernicusFetchError, LandMaskError) as exc:
        logger.error("Fetch failed, nothing written: %s", exc)
        return 1

    observations = dataframe_to_observations(df)
    if not observations:
        logger.error("Fetch returned no valid observations, nothing written.")
        return 1

    try:
        if args.wipe:
            logger.warning("--wipe: dropping `icebergs` and `observations` collections")
            await icebergs_collection().drop()
            await observations_collection().drop()

        await ensure_indexes()
        counts = await upsert_observations(observations)
        total = await count_icebergs()
        logger.info(
            "Seed complete: %d observations upserted, %d icebergs upserted, %d total in DB",
            counts["observations_upserted"],
            counts["icebergs_upserted"],
            total,
        )
        return 0
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(seed(_parse_args())))


if __name__ == "__main__":
    main()
