"""Fixed target lists and detections for tests, written by the same code as the real list."""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.data.fixed_targets import CURRENT_PARAMETERS, FixedTarget, FixedTargetList

# Metres in a degree of latitude on a sphere of the Earth's mean radius, 6,371 km.
M_PER_DEGREE = 111_195.0
FIRST_PASS = datetime(2026, 1, 5, 9, 17, 17, tzinfo=UTC)
# Twelve dates over 300 days, as a rock is seen in a year of IW passes.
A_YEAR_OF_DAYS = [round(300 * k / 11) for k in range(12)]


def moved(
    lat: float, lon: float, *, north_m: float = 0.0, east_m: float = 0.0
) -> tuple[float, float]:
    """The point `north_m` north and `east_m` east of (lat, lon)."""
    return (
        lat + north_m / M_PER_DEGREE,
        lon + east_m / (M_PER_DEGREE * math.cos(math.radians(lat))),
    )


def detections_around(
    lat: float, lon: float, *, days: Sequence[int], radius_m: float = 20.0
) -> list[tuple[float, float, datetime]]:
    """One detection per entry of `days` (days after FIRST_PASS), spaced evenly on a circle of
    `radius_m` around (lat, lon), so their centre is (lat, lon) and their spread `radius_m`."""
    detections = []
    for k, day in enumerate(days):
        angle = 2 * math.pi * k / len(days)
        north_m, east_m = radius_m * math.cos(angle), radius_m * math.sin(angle)
        point = moved(lat, lon, north_m=north_m, east_m=east_m)
        detections.append((*point, FIRST_PASS + timedelta(days=day)))
    return detections


def target(lat: float, lon: float) -> FixedTarget:
    return FixedTarget(
        latitude=lat,
        longitude=lon,
        days_seen=12,
        first_seen=date(2026, 1, 5),
        last_seen=date(2026, 11, 1),
        spread_m=20.0,
        detections=12,
    )


def write_targets(path: Path, targets: Iterable[FixedTarget]) -> Path:
    FixedTargetList(parameters=CURRENT_PARAMETERS, targets=tuple(targets)).write(path)
    return path
