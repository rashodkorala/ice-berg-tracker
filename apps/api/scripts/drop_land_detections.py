"""Remove the detections on land that seeds stored before they dropped them.

Usage:
    pnpm --filter api drop-land-detections             # dry run: prints the count, writes nothing
    pnpm --filter api drop-land-detections --apply     # deletes them

Checks every observation against the land mask at LAND_MASK_PATH, the same test the seed
uses, and with --apply deletes every observation on land. What to delete is worked out from
what the database holds, so running it again after a run that stopped partway finishes the
job, and running it after that changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from bson import ObjectId
from pymongo import DeleteOne

from app.config import get_settings
from app.data.land_mask import LandMask, LandMaskError
from app.db import close_client, observations_collection
from app.logging_config import configure_logging
from app.services.iceberg_service import bulk_write

logger = logging.getLogger("drop_land_detections")


async def drop_land_detections(*, apply: bool) -> list[ObjectId]:
    """Find the observations on land and, with `apply`, delete them. Raises `LandMaskError`.

    Returns the ids of the observations on land when it started.
    """
    land_mask = LandMask.open(get_settings().land_mask_path)
    on_land = await _observations_on_land(land_mask)
    logger.info("On land: %d observations to delete", len(on_land))
    if not apply:
        logger.info("Dry run, nothing changed. Run with --apply to delete them.")
        return on_land
    deleted = await bulk_write(
        observations_collection(), [DeleteOne({"_id": obs_id}) for obs_id in on_land]
    )
    logger.info("Deleted %d observations", deleted)
    return on_land


async def _observations_on_land(land_mask: LandMask) -> list[ObjectId]:
    ids: list[ObjectId] = []
    latitudes: list[float] = []
    longitudes: list[float] = []
    async for doc in observations_collection().find({}, {"location.coordinates": 1}):
        longitude, latitude = doc["location"]["coordinates"]
        ids.append(doc["_id"])
        latitudes.append(latitude)
        longitudes.append(longitude)
    on_land = land_mask.on_land(latitudes, longitudes)
    return [obs_id for obs_id, land in zip(ids, on_land, strict=True) if land]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Remove stored detections that lie on land")
    parser.add_argument(
        "--apply", action="store_true", help="Make the changes; without it, only count them."
    )
    # Like seed_db: drop the lone `--` that a package-manager wrapper may forward.
    return parser.parse_args([a for a in sys.argv[1:] if a != "--"])


async def run(args: argparse.Namespace) -> int:
    configure_logging(get_settings().log_level)
    try:
        await drop_land_detections(apply=args.apply)
        return 0
    except LandMaskError as exc:
        logger.error("Nothing changed: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
