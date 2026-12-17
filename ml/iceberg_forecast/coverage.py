"""Passes and how much of each cell a pass imaged.

A pass is a run of frames with less than 20 minutes between neighbours. Its frames overlap at
their edges, so a pass's footprint is their union, and a cell's look from the pass is the
share of the cell's area inside that footprint. Shares are taken in degrees: across one cell's
0.5 degrees of latitude the true area of a degree square changes by at most 1.6% (at 61N), so
a partly imaged cell's share is off by under 1.6% of itself.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import shapely

from iceberg_forecast.region import (
    CELL_HEIGHT_DEG,
    CELL_WIDTH_DEG,
    REGION_COLS,
    REGION_ROWS,
    cell_boxes,
)

PASS_GAP = timedelta(minutes=20)

# Frame outlines are simplified by this much as they are read. It is about 110 m of latitude
# and at most 80 m of longitude in the region, against cells 55 km tall. Measured on the 242
# frames of February 2024 (1.38 million vertices, 0.35 million simplified) and the 188 of
# February 2023: no cell's look from a pass moved by more than 0.0015 of a full look, and the
# month's summed looks by under 0.002%. It makes the coverage of February 2024 three times
# faster.
SIMPLIFY_TOLERANCE_DEG = 0.001


def pass_starts(frame_times: pd.Series) -> pd.Series:
    """The start of each frame's pass, the first frame time of its run."""
    ordered = frame_times.sort_values()
    new_pass = ordered.diff().fillna(PASS_GAP) >= PASS_GAP
    starts = ordered.where(new_pass).ffill()
    return starts.reindex(frame_times.index)


def pass_looks(frames: pd.DataFrame) -> pd.DataFrame:
    """Each pass's look at each cell of the forecast region it imaged.

    `frames` has `geometry` (shapely polygons in degrees) and `pass_start`. The result has
    one row per (pass, cell) with a share above zero: `pass_start`, `row`, `col` and `look`,
    the share of the cell's area the pass imaged.
    """
    boxes = cell_boxes(REGION_ROWS, REGION_COLS)
    tree = shapely.STRtree(boxes)
    cell_area = CELL_HEIGHT_DEG * CELL_WIDTH_DEG
    parts: list[pd.DataFrame] = []
    for start, geometry in frames.groupby("pass_start", sort=True)["geometry"]:
        footprint = shapely.union_all(geometry.to_numpy())
        candidates = tree.query(footprint, predicate="intersects")
        share = shapely.area(shapely.intersection(footprint, boxes[candidates])) / cell_area
        imaged = share > 0
        cells = candidates[imaged]
        parts.append(
            pd.DataFrame(
                {
                    "pass_start": start,
                    "row": REGION_ROWS[cells],
                    "col": REGION_COLS[cells],
                    "look": share[imaged],
                }
            )
        )
    if not parts:
        return pd.DataFrame(
            {
                "pass_start": pd.Series([], dtype=frames["pass_start"].dtype),
                "row": pd.Series([], dtype=np.int64),
                "col": pd.Series([], dtype=np.int64),
                "look": pd.Series([], dtype=np.float64),
            }
        )
    return pd.concat(parts, ignore_index=True)
