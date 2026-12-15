"""Fixed targets: rocks, islets, shoals and structures that Copernicus reports as icebergs.

The land mask drops detections on mapped land, but unmapped rocks and skerries, shoals and
structures still come through. They leave a signature no iceberg does: Sentinel-1 IW places
them within a few tens of metres of the same point on many days spread over months. A
drifting berg never does that, and a grounded one only for a few months.

`find_fixed_targets` is the rule that finds them. `scripts/find_fixed_targets.py` applies it
to the stored IW detections and adds what it finds to the list file `fixed_targets.json`
next to this module. The seed and `scripts/drop_fixed_target_detections.py` drop every
detection, of any feed, that `FixedTargetList.near_fixed_target` flags.

The list file is the record. Once the seed drops a target's detections, the database no
longer holds the evidence that listed it, so targets are only ever added to the file. The
file also records the rule's parameters as they were when it was written; the constants
below are what the code applies.
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Literal, Self

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import KDTree

from app.models import FeedKey

FORMAT_VERSION = 1
BUILD_COMMAND = "pnpm --filter api find-fixed-targets"

# Only Sentinel-1 IW detections list a target: it is the feed with the whole history in the
# database and the finest positions. Detections of every feed near a target are dropped.
EVIDENCE_FEED: FeedKey = "iw"
# Two IW detections this close, directly or through a chain of others, belong to one site.
# It takes in the radar's scatter around a fixed point and keeps rocks a few hundred metres
# apart as separate sites.
LINK_M = 75.0
# The largest RMS distance of a site's detections from its centre. The radar places a fixed
# target within about 25 m of the same point each time; bergs that happen to cross one spot
# scatter more widely.
MAX_SPREAD_M = 45.0
# The fewest distinct UTC dates a site is seen on. A drifting berg is not seen at one point
# on ten separate days.
MIN_DAYS = 10
# The least time from a site's first detection to its last. A berg grounded or frozen into
# landfast ice can sit still for a few months, not for half a year.
MIN_SPAN_DAYS = 180
# The least share of all IW detections within SHARE_RADIUS_M of a site's centre that the
# site itself holds. In crowded water, such as a glacier front, chance repeats can chain into
# a tight site that is only part of the crowd. It is a share within 1 km rather than "alone
# within a few km" because two rocks 200 m apart must both still pass.
MIN_SHARE_WITHIN_1KM = 0.15
SHARE_RADIUS_M = 1_000.0
# A detection of any feed this close to a target's centre is taken to be the target: wide
# enough for EW and RADARSAT, which place the same target less finely than IW does.
DROP_RADIUS_M = 150.0

# Mean Earth radius. Treating the Earth as a sphere moves a 150 m distance by under a metre.
EARTH_RADIUS_M = 6_371_000.0
# About 1 m of latitude, far below a target's spread, so a rewritten file only changes where
# a target really moved.
COORDINATE_DECIMALS = 5
SPREAD_DECIMALS = 1
# Points are compared with every target in blocks of this many, so checking the whole
# database holds a few MB of distances at a time instead of a few GB.
POINTS_PER_BLOCK = 4_096


class FixedTargetsError(RuntimeError):
    """The fixed target list file is missing or unreadable."""


class FixedTarget(BaseModel):
    """One fixed target: where IW places it, and the detections that listed it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    # Distinct UTC dates with an IW detection at the target.
    days_seen: int = Field(ge=1)
    first_seen: date
    last_seen: date
    # RMS great-circle distance of its detections from its position, in metres.
    spread_m: float = Field(ge=0)
    detections: int = Field(ge=1)

    @model_validator(mode="after")
    def _evidence_adds_up(self) -> Self:
        if self.first_seen > self.last_seen:
            raise ValueError(f"first_seen {self.first_seen} is after last_seen {self.last_seen}")
        if self.days_seen > self.detections:
            raise ValueError(f"{self.days_seen} days_seen from {self.detections} detections")
        return self


class RuleParameters(BaseModel):
    """The rule's parameters, as the list file records them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_feed: FeedKey
    link_m: float
    max_spread_m: float
    min_days: int
    min_span_days: int
    min_share_within_1km: float
    drop_radius_m: float


CURRENT_PARAMETERS = RuleParameters(
    evidence_feed=EVIDENCE_FEED,
    link_m=LINK_M,
    max_spread_m=MAX_SPREAD_M,
    min_days=MIN_DAYS,
    min_span_days=MIN_SPAN_DAYS,
    min_share_within_1km=MIN_SHARE_WITHIN_1KM,
    drop_radius_m=DROP_RADIUS_M,
)


class FixedTargetList(BaseModel):
    """The list file: the targets whose detections the seed and the cleanup drop."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: Literal[1] = FORMAT_VERSION
    parameters: RuleParameters
    # Sorted by latitude, then longitude.
    targets: tuple[FixedTarget, ...]

    @field_validator("targets")
    @classmethod
    def _sorted(cls, targets: tuple[FixedTarget, ...]) -> tuple[FixedTarget, ...]:
        return tuple(sorted(targets, key=lambda target: (target.latitude, target.longitude)))

    @classmethod
    def load(cls, path: Path) -> FixedTargetList:
        """Read the list file at `path`; raises `FixedTargetsError` if it is missing or is not
        a valid list."""
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise FixedTargetsError(
                f"No fixed target list at {path.resolve()}: it is committed as "
                "apps/api/app/data/fixed_targets.json, so restore it from git, or point "
                "FIXED_TARGETS_PATH at one."
            ) from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise FixedTargetsError(f"Cannot read {path.resolve()}: {exc}") from exc
        try:
            return cls.model_validate_json(text)
        except ValidationError as exc:
            raise FixedTargetsError(
                f"{path.resolve()} is not a valid fixed target list: {exc}"
            ) from exc

    def write(self, path: Path) -> None:
        """Write the list to `path`, replacing any file there, one target per line so that a
        diff shows each target added.

        The file is written next to `path` and renamed into place, so a reader never sees
        half a file.
        """
        rows = [f"    {json.dumps(target.model_dump(mode='json'))}" for target in self.targets]
        targets = "[\n" + ",\n".join(rows) + "\n  ]" if rows else "[]"
        text = (
            "{\n"
            f'  "format_version": {json.dumps(self.format_version)},\n'
            f'  "parameters": {json.dumps(self.parameters.model_dump(mode="json"))},\n'
            f'  "targets": {targets}\n'
            "}\n"
        )
        partial = path.with_name(f"{path.name}.partial")
        partial.write_text(text, encoding="utf-8")
        os.replace(partial, path)

    def near_fixed_target(self, lat: ArrayLike, lon: ArrayLike) -> NDArray[np.bool_]:
        """True for each point (degrees north and east) within DROP_RADIUS_M of a target."""
        lat, lon = _points(lat, lon)
        near = np.zeros(lat.shape, dtype=bool)
        if not self.targets:
            return near
        target_lat = np.array([target.latitude for target in self.targets])
        target_lon = np.array([target.longitude for target in self.targets])
        for start in range(0, lat.size, POINTS_PER_BLOCK):
            block = slice(start, start + POINTS_PER_BLOCK)
            metres = _great_circle_m(lat[block, None], lon[block, None], target_lat, target_lon)
            near[block] = (metres <= DROP_RADIUS_M).any(axis=1)
        return near


def find_fixed_targets(lat: ArrayLike, lon: ArrayLike, observed_at: ArrayLike) -> list[FixedTarget]:
    """The fixed targets among EVIDENCE_FEED detections at `lat`, `lon` (degrees north and
    east) seen at `observed_at` (UTC), sorted by latitude, then longitude.

    1. Detections within LINK_M of each other, directly or through others, form a site.
    2. A site's centre is the mean position of its detections; its spread is their RMS
       distance from the centre.
    3. A site is a fixed target when its spread is at most MAX_SPREAD_M, it was seen on at
       least MIN_DAYS distinct UTC dates, its first and last detections are at least
       MIN_SPAN_DAYS apart, and it holds at least MIN_SHARE_WITHIN_1KM of all the given
       detections within SHARE_RADIUS_M of its centre.
    """
    lat, lon = _points(lat, lon)
    observed_at = np.asarray(observed_at).astype("datetime64[s]")
    if observed_at.shape != lat.shape:
        raise ValueError(f"observed_at {observed_at.shape} must match lat and lon {lat.shape}")
    if lat.size == 0:
        return []

    xyz = _unit_vectors(lat, lon)
    tree = KDTree(xyz)
    targets: list[FixedTarget] = []
    # A site of fewer detections than MIN_DAYS cannot have been seen on MIN_DAYS dates.
    for members in _sites(tree, min_detections=MIN_DAYS):
        centre = xyz[members].mean(axis=0)
        centre /= np.linalg.norm(centre)
        centre_lat, centre_lon = _lat_lon(centre)
        metres = _great_circle_m(lat[members], lon[members], centre_lat, centre_lon)
        spread_m = float(np.sqrt(np.mean(metres**2)))
        seen = observed_at[members]
        days_seen = np.unique(seen.astype("datetime64[D]")).size
        if (
            spread_m > MAX_SPREAD_M
            or days_seen < MIN_DAYS
            or seen.max() - seen.min() < np.timedelta64(MIN_SPAN_DAYS, "D")
        ):
            continue
        nearby = tree.query_ball_point(centre, _chord(SHARE_RADIUS_M), return_length=True)
        if members.size / nearby < MIN_SHARE_WITHIN_1KM:
            continue
        targets.append(
            FixedTarget(
                latitude=round(centre_lat, COORDINATE_DECIMALS),
                longitude=round(centre_lon, COORDINATE_DECIMALS),
                days_seen=days_seen,
                first_seen=seen.min().astype("datetime64[D]").item(),
                last_seen=seen.max().astype("datetime64[D]").item(),
                spread_m=round(spread_m, SPREAD_DECIMALS),
                detections=int(members.size),
            )
        )
    return sorted(targets, key=lambda target: (target.latitude, target.longitude))


def _sites(tree: KDTree, *, min_detections: int) -> Iterator[NDArray[np.intp]]:
    """The indices of each site's detections, for the sites of `min_detections` or more."""
    pairs = tree.query_pairs(_chord(LINK_M), output_type="ndarray")
    links = coo_matrix(
        (np.ones(len(pairs), dtype=np.int8), (pairs[:, 0], pairs[:, 1])), shape=(tree.n, tree.n)
    )
    _, site_of = connected_components(links, directed=False)
    by_site = np.argsort(site_of, kind="stable")
    sizes = np.bincount(site_of)
    ends = np.cumsum(sizes)
    for site in np.flatnonzero(sizes >= min_detections):
        yield by_site[ends[site] - sizes[site] : ends[site]]


def _points(lat: ArrayLike, lon: ArrayLike) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    lat = np.asarray(lat, dtype=np.float64)
    lon = np.asarray(lon, dtype=np.float64)
    if lat.ndim != 1 or lat.shape != lon.shape:
        raise ValueError(f"lat {lat.shape} and lon {lon.shape} must be 1-D and the same length")
    return lat, lon


def _great_circle_m(
    lat1: ArrayLike, lon1: ArrayLike, lat2: ArrayLike, lon2: ArrayLike
) -> NDArray[np.float64]:
    """Haversine distance in metres, broadcast over the arguments."""
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    half_dphi = (phi2 - phi1) / 2
    half_dlam = np.radians(np.subtract(lon2, lon1)) / 2
    a = np.sin(half_dphi) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(half_dlam) ** 2
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(np.minimum(a, 1.0)))


def _unit_vectors(lat: NDArray[np.float64], lon: NDArray[np.float64]) -> NDArray[np.float64]:
    phi, lam = np.radians(lat), np.radians(lon)
    return np.column_stack((np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)))


def _lat_lon(unit_vector: NDArray[np.float64]) -> tuple[float, float]:
    x, y, z = unit_vector
    return float(np.degrees(np.arcsin(z))), float(np.degrees(np.arctan2(y, x)))


def _chord(metres: float) -> float:
    """The straight-line distance, on a unit sphere, between points `metres` apart on Earth.

    The tree measures straight lines between unit vectors, which keeps distances true at
    every latitude and across the antimeridian.
    """
    return 2 * np.sin(metres / EARTH_RADIUS_M / 2)
