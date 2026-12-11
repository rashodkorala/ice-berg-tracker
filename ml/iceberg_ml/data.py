"""Load the Statoil/C-CORE chips and split them into folds.

The data is never copied anywhere tracked (competition rule 7B).
The incidence angle is dropped on load: its "na" values are all ships, so it leaks the label.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold

SIDE = 75
N_FOLDS = 5
SEED = 42


@dataclass(frozen=True)
class Chips:
    """Radar chips in decibels, shape (n, 2, 75, 75): channel 0 is HH, channel 1 is HV."""

    x: np.ndarray
    y: np.ndarray  # 1 = iceberg, 0 = ship


def load_chips(path: Path) -> Chips:
    df = pd.read_json(path)
    hh = np.stack(df["band_1"].map(np.asarray)).reshape(-1, SIDE, SIDE)
    hv = np.stack(df["band_2"].map(np.asarray)).reshape(-1, SIDE, SIDE)
    x = np.stack([hh, hv], axis=1).astype(np.float32)
    y = df["is_iceberg"].to_numpy(dtype=np.int64)
    return Chips(x=x, y=y)


def folds(y: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """5-fold stratified split, fixed seed, so every model sees the same folds."""
    splitter = StratifiedKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED)
    return list(splitter.split(np.zeros(len(y)), y))
