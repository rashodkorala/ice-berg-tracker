"""The gradient boosting forecast: its settings, its fit, and the fitted model as the model
files keep it.

It lives in a module of its own because `train` runs as `__main__`, and a class defined there
would be saved as `__main__.Model`, which `predict` cannot load.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

SEED = 0


@dataclass(frozen=True)
class Settings:
    learning_rate: float
    max_depth: int
    max_iter: int


@dataclass(frozen=True)
class Model:
    """The fitted gradient boosting model, whose forecast is capped at the largest label among
    the rows it was fitted on: the Poisson loss's log link can run far past anything seen."""

    regressor: HistGradientBoostingRegressor
    features: tuple[str, ...]
    cap: float
    settings: Settings

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return np.minimum(self.regressor.predict(rows[list(self.features)]), self.cap)

    def chosen(self) -> dict[str, Any]:
        return asdict(self.settings)


SETTINGS_GRID = tuple(
    Settings(learning_rate, max_depth, max_iter)
    for learning_rate in (0.05, 0.1)
    for max_depth in (3, 6)
    for max_iter in (100, 300)
)


def fit(rows: pd.DataFrame, features: Sequence[str], settings: Settings) -> Model:
    """The Poisson gradient boosting model, weighted by the looks of the label week."""
    regressor = HistGradientBoostingRegressor(
        loss="poisson",
        learning_rate=settings.learning_rate,
        max_depth=settings.max_depth,
        max_iter=settings.max_iter,
        early_stopping=False,
        random_state=SEED,
    )
    regressor.fit(rows[list(features)], rows["label"], sample_weight=rows["label_looks"])
    return Model(
        regressor=regressor,
        features=tuple(features),
        cap=float(rows["label"].max()),
        settings=settings,
    )


@dataclass(frozen=True)
class SqrtModel:
    """A gradient boosting model of the square root of the label, fitted with squared error; its
    forecast is the square of the model's, capped at the largest label it was fitted on."""

    regressor: HistGradientBoostingRegressor
    features: tuple[str, ...]
    cap: float
    settings: Settings

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        root = np.maximum(self.regressor.predict(rows[list(self.features)]), 0.0)
        return np.minimum(root**2, self.cap)

    def chosen(self) -> dict[str, Any]:
        return asdict(self.settings)


def fit_sqrt(rows: pd.DataFrame, features: Sequence[str], settings: Settings) -> SqrtModel:
    """The square-root model, weighted by the looks of the label week."""
    regressor = HistGradientBoostingRegressor(
        loss="squared_error",
        learning_rate=settings.learning_rate,
        max_depth=settings.max_depth,
        max_iter=settings.max_iter,
        early_stopping=False,
        random_state=SEED,
    )
    regressor.fit(rows[list(features)], np.sqrt(rows["label"]), sample_weight=rows["label_looks"])
    return SqrtModel(
        regressor=regressor,
        features=tuple(features),
        cap=float(rows["label"].max()),
        settings=settings,
    )
