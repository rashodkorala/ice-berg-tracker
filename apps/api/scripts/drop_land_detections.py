"""Remove the detections on land that seeds stored before they dropped them.

Usage:
    pnpm --filter api drop-land-detections             # dry run: prints counts, writes nothing
    pnpm --filter api drop-land-detections --apply     # makes the changes

Checks every observation, and every iceberg's latest observation, against the land mask at
LAND_MASK_PATH, the same test the seed uses. With --apply it:

- deletes every iceberg whose latest observation is on land and that has no observation
  in water;
- points every other such iceberg at its newest observation in water;
- deletes every observation on land.

Each step is worked out from what the database holds, so running it again after a run that
stopped partway finishes the job.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

from bson import ObjectId
from pymongo import DeleteOne, UpdateOne

from app.config import get_settings
from app.data.land_mask import LandMask, LandMaskError
from app.db import close_client, icebergs_collection, observations_collection
from app.logging_config import configure_logging
from app.models import Observation
from app.services.iceberg_service import bulk_write, latest_observation_fields

logger = logging.getLogger("drop_land_detections")


@dataclass(frozen=True)
class StoredObservation:
    id: ObjectId
    iceberg_name: str
    observed_at: datetime
    latitude: float
    longitude: float


@dataclass(frozen=True)
class StoredIceberg:
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Cleanup:
    observations_on_land: list[ObjectId]
    icebergs_to_delete: list[str]
    # Iceberg name -> the observation in water to make its latest.
    icebergs_to_repoint: dict[str, ObjectId]


def plan(
    observations: list[StoredObservation], icebergs: list[StoredIceberg], land_mask: LandMask
) -> Cleanup:
    """What to delete and repoint, worked out from what is stored now."""
    obs_on_land = land_mask.on_land(
        [obs.latitude for obs in observations], [obs.longitude for obs in observations]
    )
    newest_in_water: dict[str, StoredObservation] = {}
    for obs, on_land in zip(observations, obs_on_land, strict=True):
        newest = newest_in_water.get(obs.iceberg_name)
        if not on_land and (newest is None or obs.observed_at > newest.observed_at):
            newest_in_water[obs.iceberg_name] = obs

    iceberg_on_land = land_mask.on_land(
        [iceberg.latitude for iceberg in icebergs], [iceberg.longitude for iceberg in icebergs]
    )
    stranded = [
        iceberg.name for iceberg, on_land in zip(icebergs, iceberg_on_land, strict=True) if on_land
    ]
    return Cleanup(
        observations_on_land=[
            obs.id for obs, on_land in zip(observations, obs_on_land, strict=True) if on_land
        ],
        icebergs_to_delete=[name for name in stranded if name not in newest_in_water],
        icebergs_to_repoint={
            name: newest_in_water[name].id for name in stranded if name in newest_in_water
        },
    )


async def drop_land_detections(*, apply: bool) -> Cleanup:
    """Work out the cleanup and, with `apply`, make it. Raises `LandMaskError`."""
    land_mask = LandMask.open(get_settings().land_mask_path)
    cleanup = plan(await _stored_observations(), await _stored_icebergs(), land_mask)
    logger.info(
        "On land: %d observations to delete, %d icebergs to delete, %d icebergs to point at "
        "their newest observation in water",
        len(cleanup.observations_on_land),
        len(cleanup.icebergs_to_delete),
        len(cleanup.icebergs_to_repoint),
    )
    if apply:
        await _apply(cleanup)
    else:
        logger.info("Dry run, nothing changed. Run with --apply to make these changes.")
    return cleanup


async def _stored_observations() -> list[StoredObservation]:
    cursor = observations_collection().find(
        {}, {"iceberg_name": 1, "observed_at": 1, "location.coordinates": 1}
    )
    observations = []
    async for doc in cursor:
        longitude, latitude = doc["location"]["coordinates"]
        observations.append(
            StoredObservation(
                id=doc["_id"],
                iceberg_name=doc["iceberg_name"],
                observed_at=doc["observed_at"],
                latitude=latitude,
                longitude=longitude,
            )
        )
    return observations


async def _stored_icebergs() -> list[StoredIceberg]:
    cursor = icebergs_collection().find(
        {}, {"name": 1, "latest_observation.latitude": 1, "latest_observation.longitude": 1}
    )
    icebergs = []
    async for doc in cursor:
        latest = doc.get("latest_observation")
        # Records stored before their first observation have no position to check.
        if latest is not None:
            icebergs.append(StoredIceberg(doc["name"], latest["latitude"], latest["longitude"]))
    return icebergs


async def _apply(cleanup: Cleanup) -> None:
    now = datetime.now(UTC)
    newest: list[Observation] = []
    if cleanup.icebergs_to_repoint:
        cursor = observations_collection().find(
            {"_id": {"$in": list(cleanup.icebergs_to_repoint.values())}}, {"_id": 0, "raw_data": 0}
        )
        newest = [Observation.model_validate(doc) async for doc in cursor]
    repointed = await bulk_write(
        icebergs_collection(),
        [
            UpdateOne({"name": obs.iceberg_name}, {"$set": latest_observation_fields(obs, now)})
            for obs in newest
        ],
    )
    icebergs_deleted = await bulk_write(
        icebergs_collection(), [DeleteOne({"name": name}) for name in cleanup.icebergs_to_delete]
    )
    observations_deleted = await bulk_write(
        observations_collection(),
        [DeleteOne({"_id": obs_id}) for obs_id in cleanup.observations_on_land],
    )
    logger.info(
        "Deleted %d observations and %d icebergs; pointed %d icebergs at an observation in water",
        observations_deleted,
        icebergs_deleted,
        repointed,
    )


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
