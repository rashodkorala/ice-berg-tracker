"""Rules F1 to F4, which drop detections that are not icebergs or that count one berg twice.

Each rule is a pure function of the detections that returns which ones it keeps, so the table
can count what each rule dropped. Distances are chords between points on a sphere of the
Earth's mean radius: under 1 km a chord and the arc differ by less than a micrometre.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import KDTree

from iceberg_forecast.sources import FixedTarget

EARTH_RADIUS_M = 6_371_000.0

# F1: a detection this close to an AIS ship track is a ship.
SHIP_AIS_KM = 2.0
# F2: two detections of one pass this close are one berg seen twice.
SAME_BERG_M = 200.0
# F3: detections this close on this many dates in this many calendar years mark a fixed spot.
FIXED_SPOT_M = 100.0
FIXED_SPOT_MIN_DATES = 4
FIXED_SPOT_MIN_YEARS = 2
# F4: a detection this close to a listed fixed target is the target.
FIXED_TARGET_M = 150.0
# The ice edge variant and the ice edge feature: a detection this close to the ice edge may be
# a floe.
ICE_EDGE_KM = 10.0


def keep_not_ships(detections: pd.DataFrame) -> pd.Series:
    """F1: drop detections under 2.0 km from a ship track. A null `ais_km`, which is every
    detection of a year whose files carry no ship distances, is kept."""
    return ~(detections["ais_km"] < SHIP_AIS_KM)


def keep_one_per_berg(detections: pd.DataFrame) -> pd.Series:
    """F2: of detections of one pass (`pass_start`) within 200 m of each other, directly or
    through a chain of others, keep the first in the frame's order (`observed_at`, `lat`,
    `lon`)."""
    order = np.lexsort(
        (
            detections["lon"].to_numpy(),
            detections["lat"].to_numpy(),
            _naive_utc(detections["observed_at"]),
        )
    )
    xyz = _xyz(detections["lat"].to_numpy()[order], detections["lon"].to_numpy()[order])
    passes = pd.factorize(detections["pass_start"])[0][order]
    pairs = KDTree(xyz).query_pairs(SAME_BERG_M, output_type="ndarray")
    pairs = pairs[passes[pairs[:, 0]] == passes[pairs[:, 1]]]
    n = len(order)
    _, component = connected_components(
        coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n)),
        directed=False,
    )
    # Positions are in frame order, so the first position of each component is its first
    # detection.
    first_of_component = np.zeros(n, dtype=bool)
    first_of_component[np.unique(component, return_index=True)[1]] = True
    keep = np.empty(n, dtype=bool)
    keep[order] = first_of_component
    return pd.Series(keep, index=detections.index)


def find_fixed_spots(detections: pd.DataFrame) -> npt.NDArray[np.float64]:
    """F3: the detections whose 100 m neighbourhood holds detections on 4 or more distinct
    UTC dates in 2 or more calendar years, as (lat, lon) rows. Each is the centre of a fixed
    spot.

    The neighbourhood of a detection counts the detection itself. Taking discs around each
    detection, not chains of detections, keeps a crowd of bergs from linking into one spot.
    """
    lat, lon = detections["lat"].to_numpy(), detections["lon"].to_numpy()
    pairs = KDTree(_xyz(lat, lon)).query_pairs(FIXED_SPOT_M, output_type="ndarray")
    n = len(detections)
    centre = np.concatenate([np.arange(n), pairs[:, 0], pairs[:, 1]])
    member = np.concatenate([np.arange(n), pairs[:, 1], pairs[:, 0]])
    day = _naive_utc(detections["observed_at"]).astype("datetime64[D]")
    year = day.astype("datetime64[Y]")
    counts = (
        pd.DataFrame({"centre": centre, "day": day[member], "year": year[member]})
        .groupby("centre")
        .agg(dates=("day", "nunique"), years=("year", "nunique"))
    )
    fixed = counts.index[
        (counts["dates"] >= FIXED_SPOT_MIN_DATES) & (counts["years"] >= FIXED_SPOT_MIN_YEARS)
    ].to_numpy()
    return np.column_stack([lat[fixed], lon[fixed]])


def keep_away_from_fixed_spots(
    detections: pd.DataFrame, spot_centres: npt.NDArray[np.float64]
) -> pd.Series:
    """F3: drop every detection within 100 m of a fixed spot's centre."""
    return _keep_away_from(detections, spot_centres, FIXED_SPOT_M)


def keep_away_from_fixed_targets(
    detections: pd.DataFrame, targets: Sequence[FixedTarget]
) -> pd.Series:
    """F4: drop every detection within 150 m of a listed fixed target."""
    points = np.array([(target.lat, target.lon) for target in targets], dtype=np.float64)
    return _keep_away_from(detections, points.reshape(-1, 2), FIXED_TARGET_M)


def keep_off_ice_edge(detections: pd.DataFrame) -> pd.Series:
    """The variant's filter: drop detections 10 km or less from the ice edge. A null
    `icedist_km` is kept."""
    return ~(detections["icedist_km"] <= ICE_EDGE_KM)


def _keep_away_from(
    detections: pd.DataFrame, points: npt.NDArray[np.float64], radius_m: float
) -> pd.Series:
    if len(points) == 0 or detections.empty:
        return pd.Series(True, index=detections.index)
    distance_m, _ = KDTree(_xyz(points[:, 0], points[:, 1])).query(
        _xyz(detections["lat"].to_numpy(), detections["lon"].to_numpy()),
        distance_upper_bound=2 * radius_m,
    )
    # KDTree reports inf for a detection with no point within the bound.
    return pd.Series(distance_m > radius_m, index=detections.index)


def _naive_utc(observed_at: pd.Series) -> npt.NDArray[np.datetime64]:
    return observed_at.dt.tz_convert(None).to_numpy(dtype="datetime64[us]")


def _xyz(lat: npt.ArrayLike, lon: npt.ArrayLike) -> npt.NDArray[np.float64]:
    lat_rad, lon_rad = np.radians(lat), np.radians(lon)
    return EARTH_RADIUS_M * np.column_stack(
        [
            np.cos(lat_rad) * np.cos(lon_rad),
            np.cos(lat_rad) * np.sin(lon_rad),
            np.sin(lat_rad),
        ]
    )
