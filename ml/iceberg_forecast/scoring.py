"""How a forecast is scored: the rows it is scored on (rule F8), the three scores, and skill
against a baseline."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from sklearn.metrics import mean_poisson_deviance

# A forecast of exactly 0 has infinite Poisson deviance when a berg shows up, so for the
# deviance every forecaster's value is floored at this.
DEVIANCE_FLOOR = 0.01


def scorable(rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with a label whose rate this week is known (rule F8)."""
    return rows[rows["label"].notna() & rows["rate"].notna()]


def mean_absolute_error(label: pd.Series, forecast: pd.Series) -> float:
    return float(np.mean(np.abs(forecast - label)))


def root_mean_squared_error(label: pd.Series, forecast: pd.Series) -> float:
    return float(np.sqrt(np.mean((forecast - label) ** 2)))


def poisson_deviance(label: pd.Series, forecast: pd.Series) -> float:
    """The mean Poisson deviance, with the forecast floored at DEVIANCE_FLOOR."""
    return float(mean_poisson_deviance(label, np.maximum(forecast, DEVIANCE_FLOOR)))


SCORES: dict[str, Callable[[pd.Series, pd.Series], float]] = {
    "mae": mean_absolute_error,
    "rmse": root_mean_squared_error,
    "poisson_deviance": poisson_deviance,
}


def skill(score: float, baseline_score: float) -> float | None:
    """`1 - score / baseline_score`, or None where the baseline scores 0: no skill can be
    measured against a perfect baseline."""
    return 1 - score / baseline_score if baseline_score else None
