"""Fetch the Copernicus Marine iceberg scans not yet stored and store each in MongoDB.

Usage:
    pnpm --filter api seed                     # store the window's scans not stored yet
    pnpm --filter api seed:wipe                # drop observations and scans, then store the window
    pnpm --filter api exec … --wipe            # uv inserts `--`; we strip stray `--`

    uv runs as `python -m scripts.seed_db -- --wipe`; the lone `--` is stripped so
    argparse receives only `--wipe`.

A scan is everything one feed published with a window ending on one UTC date. The seed
looks at each feed's scans for the last SCAN_LOOKBACK_DAYS UTC dates ending today, skips
those already in the `scans` registry, and stores the rest oldest first, one at a time:
download, drop ships, land and fixed targets, upsert its observations, then register it. A
scan with no file yet is left for a later run.

Exits non-zero before touching the database when the Copernicus login, the land mask
(LAND_MASK_PATH) or the fixed target list (FIXED_TARGETS_PATH) is missing or unreadable.

Exits non-zero after storing every scan it can when a scan's download or file fails, or a
detection lies outside the land mask (that scan stays unregistered for a later run to try
again), or when a feed has no registered scan in the whole window.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import UTC, date, datetime

from app.config import get_settings
from app.data.copernicus_fetcher import (
    FEED_BY_KEY,
    FEEDS,
    CopernicusFetchError,
    CopernicusLogin,
    fetch_scan,
    lookback_dates,
    scans_to_fetch,
)
from app.data.fixed_targets import FixedTargetList, FixedTargetsError
from app.data.land_mask import LandMask, LandMaskError
from app.data.parser import dataframe_to_observations
from app.db import OBSERVATIONS, SCANS, close_client, ensure_indexes, get_db
from app.logging_config import configure_logging
from app.models import ScanKey
from app.services.iceberg_service import (
    count_observations,
    ingest_scan,
    newest_scan,
    registered_scans,
)

logger = logging.getLogger("seed_db")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed MongoDB with iceberg data")
    parser.add_argument(
        "--wipe",
        action="store_true",
        help="Drop `observations` and `scans` before storing (clean slate).",
    )
    # uv run ... script -- ... forwards args after a `--` separator; Python still
    # receives that lone `--`, which argparse rejects unless we drop it.
    filtered = [a for a in sys.argv[1:] if a != "--"]
    return parser.parse_args(filtered)


async def seed(args: argparse.Namespace, *, today: date) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    window = lookback_dates(today, settings.scan_lookback_days)
    logger.info("Starting seed run (window %s to %s, wipe=%s)", window[0], window[-1], args.wipe)

    try:
        login = CopernicusLogin(
            settings.copernicusmarine_service_username,
            settings.copernicusmarine_service_password,
        )
        land_mask = LandMask.open(settings.land_mask_path)
        fixed_targets = FixedTargetList.load(settings.fixed_targets_path)
    except (CopernicusFetchError, LandMaskError, FixedTargetsError) as exc:
        logger.error("Cannot start, nothing written: %s", exc)
        return 1
    logger.info(
        "Dropping detections at the %d fixed targets in %s",
        len(fixed_targets.targets),
        settings.fixed_targets_path,
    )

    try:
        db = get_db()
        if args.wipe:
            logger.warning("--wipe: dropping the `%s` and `%s` collections", OBSERVATIONS, SCANS)
            await db.drop_collection(OBSERVATIONS)
            await db.drop_collection(SCANS)
        await ensure_indexes(db)

        todo = scans_to_fetch(window, await registered_scans(since=window[0]))
        stored: list[ScanKey] = []
        failed: list[ScanKey] = []
        for scan in todo:
            try:
                fetched = fetch_scan(
                    scan,
                    ship_filter_km=settings.ship_filter_km,
                    land_mask=land_mask,
                    fixed_targets=fixed_targets,
                    login=login,
                )
            except (CopernicusFetchError, LandMaskError) as exc:
                logger.error("%s: not registered, a later run tries again. %s", _name(scan), exc)
                failed.append(scan)
                continue
            if fetched is None:
                logger.info("%s: no file yet, a later run tries again", _name(scan))
                continue
            observations = dataframe_to_observations(fetched.observations)
            if not observations:
                logger.warning("%s: no detections to store; registering it with 0", _name(scan))
            await ingest_scan(scan, fetched.files, observations)
            stored.append(scan)

        if stored:
            logger.info(
                "Stored %d scans; %d observations in the database",
                len(stored),
                await count_observations(),
            )
        else:
            logger.info("Nothing new to store")
        if failed:
            logger.error(
                "%d scans failed and stay unregistered: %s",
                len(failed),
                "; ".join(_name(scan) for scan in failed),
            )
        stale = await _log_stale_feeds(window)
        return 1 if failed or stale else 0
    finally:
        await close_client()


async def _log_stale_feeds(window: list[date]) -> int:
    """Log each feed with no scan registered in `window`; returns how many."""
    stale = 0
    for feed in FEEDS:
        newest = await newest_scan(feed.key)
        if newest is not None and newest.scan_date.date() >= window[0]:
            continue
        stale += 1
        logger.error(
            "%s (%s) has no scan registered for %s to %s; its newest is %s",
            feed.label,
            feed.dataset_id,
            window[0],
            window[-1],
            newest.scan_date.date() if newest else "none",
        )
    return stale


def _name(scan: ScanKey) -> str:
    return f"{FEED_BY_KEY[scan.feed].label} scan ending {scan.scan_date.date()}"


def main() -> None:
    sys.exit(asyncio.run(seed(_parse_args(), today=datetime.now(UTC).date())))


if __name__ == "__main__":
    main()
