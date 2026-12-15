"""Add the fixed targets that the stored IW detections show to the committed list file.

Usage:
    pnpm --filter api find-fixed-targets            # dry run: prints the counts, writes nothing
    pnpm --filter api find-fixed-targets --write    # adds the new targets to the list file

Reads every stored detection of the evidence feed (IW) from the database MONGODB_DB names,
and never writes to it. Applies the rule in app/data/fixed_targets.py, then merges what it
finds into the list at FIXED_TARGETS_PATH (app/data/fixed_targets.json unless set): every
target already listed stays as it is, and a target found is added only if it is farther
than DROP_RADIUS_M from every listed one.

It never removes a target. Once the seed drops a target's detections, the database no
longer holds the evidence that listed it, so the file is the record.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import UTC

import numpy as np

from app.config import get_settings
from app.data.fixed_targets import (
    CURRENT_PARAMETERS,
    EVIDENCE_FEED,
    FixedTarget,
    FixedTargetList,
    FixedTargetsError,
    find_fixed_targets,
)
from app.db import close_client, observations_collection
from app.logging_config import configure_logging

logger = logging.getLogger("find_fixed_targets")


async def build_list(*, write: bool) -> FixedTargetList:
    """The listed targets plus the new ones the database shows; with `write`, saved to the
    list file. Raises `FixedTargetsError` when the list file is missing or malformed."""
    path = get_settings().fixed_targets_path
    listed = FixedTargetList.load(path)
    found = await _targets_in_database()
    new = _not_listed(listed, found)
    merged = FixedTargetList(parameters=CURRENT_PARAMETERS, targets=(*listed.targets, *new))
    logger.info(
        "%d targets listed in %s; the %s detections show %d targets, %d of them not listed yet",
        len(listed.targets),
        path,
        EVIDENCE_FEED,
        len(found),
        len(new),
    )
    if not write:
        logger.info("Dry run, nothing written. Run with --write to add the %d new ones.", len(new))
        return merged
    merged.write(path)
    logger.info("Wrote %d targets to %s", len(merged.targets), path)
    return merged


async def _targets_in_database() -> list[FixedTarget]:
    lat: list[float] = []
    lon: list[float] = []
    observed_at = []
    async for doc in observations_collection().find(
        {"feed": EVIDENCE_FEED}, {"location.coordinates": 1, "observed_at": 1}
    ):
        longitude, latitude = doc["location"]["coordinates"]
        lat.append(latitude)
        lon.append(longitude)
        # numpy's datetime64 holds no time zone, so it gets UTC without one.
        observed_at.append(doc["observed_at"].astimezone(UTC).replace(tzinfo=None))
    logger.info("Read %d %s detections", len(lat), EVIDENCE_FEED)
    return find_fixed_targets(lat, lon, np.array(observed_at, dtype="datetime64[s]"))


def _not_listed(listed: FixedTargetList, found: list[FixedTarget]) -> list[FixedTarget]:
    """The targets in `found` farther than DROP_RADIUS_M from every listed target."""
    near = listed.near_fixed_target([t.latitude for t in found], [t.longitude for t in found])
    return [target for target, is_listed in zip(found, near, strict=True) if not is_listed]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Add the fixed targets the stored IW detections show to the list file"
    )
    parser.add_argument(
        "--write", action="store_true", help="Write the list file; without it, only count."
    )
    # Like seed_db: drop the lone `--` that a package-manager wrapper may forward.
    return parser.parse_args([a for a in sys.argv[1:] if a != "--"])


async def run(args: argparse.Namespace) -> int:
    configure_logging(get_settings().log_level)
    try:
        await build_list(write=args.write)
        return 0
    except FixedTargetsError as exc:
        logger.error("Nothing written: %s", exc)
        return 1
    finally:
        await close_client()


def main() -> None:
    sys.exit(asyncio.run(run(_parse_args())))


if __name__ == "__main__":
    main()
