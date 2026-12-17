"""The forecasters the fold harness compares, registered by name in CANDIDATES.

A candidate is fitted on a History: the table rows of a fold's fitting years and nothing else.
The forecaster it returns is then asked for one week at a time, in week order, with each row's
features and without its label, so a forecast for week `t` can use nothing from a later week
of the year it forecasts. Every fitted forecaster can be saved with joblib.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt
import pandas as pd

from iceberg_forecast.features import (
    YearCubes,
    climatology_forecast,
    feature_names,
    feature_rows,
    icedist_available,
)
from iceberg_forecast.model import SETTINGS_GRID, Model, Settings, fit
from iceberg_forecast.scoring import poisson_deviance, scorable


@dataclass(frozen=True)
class History:
    """What a candidate may learn from: the table rows of a fold's fitting years."""

    years: tuple[int, ...]
    table: pd.DataFrame
    cubes: dict[int, YearCubes]
    # The rows of the fitting years that have a label (rule F6), each with its climatology
    # from the other fitting years (rule F7).
    rows: pd.DataFrame


class Forecaster(Protocol):
    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        """Each row's forecast `rate` for the week after its own. The rows are one week's,
        with every feature column and no `label` or `label_looks`."""
        ...


class Candidate(Protocol):
    def fit(self, history: History) -> Forecaster: ...


@runtime_checkable
class Choosing(Protocol):
    """A forecaster whose fit chose settings from its history."""

    def chosen(self) -> dict[str, Any]:
        """The settings its fit chose, by name."""
        ...


def chosen(forecaster: Forecaster) -> dict[str, Any]:
    """The settings a fitted forecaster chose, or none for one that chooses nothing."""
    return forecaster.chosen() if isinstance(forecaster, Choosing) else {}


class CandidateError(ValueError):
    """A candidate cannot be fitted on the history it was given."""


class Persistence:
    """Next week equals this week."""

    def fit(self, history: History) -> Persistence:
        return self

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return rows["rate"].to_numpy(dtype=np.float64)


class Zero:
    """No bergs anywhere."""

    def fit(self, history: History) -> Zero:
        return self

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return np.zeros(len(rows))


@dataclass(frozen=True)
class ClimatologyForecast:
    """The cell's mean rate around the label week in the fitted years, else the region's."""

    cubes: tuple[YearCubes, ...]

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return climatology_forecast(rows, list(self.cubes)).to_numpy(dtype=np.float64)


class Climatology:
    def fit(self, history: History) -> ClimatologyForecast:
        return ClimatologyForecast(tuple(history.cubes[year] for year in history.years))


@dataclass(frozen=True)
class SecondRun:
    """The method train runs since the second run, on a fold's fitting years: fit on all of them
    but the last, pick settings from the grid by Poisson deviance on the last, then refit on all
    of them with the settings picked."""

    grid: Sequence[Settings] = SETTINGS_GRID

    def fit(self, history: History) -> Model:
        *train_years, select_year = history.years
        features = feature_names(icedist_available(history.table))
        picking = feature_rows(history.cubes, history.years, climatology_years=train_years)
        train = picking[picking["iso_year"].isin(train_years) & picking["label"].notna()]
        select = scorable(picking[picking["iso_year"] == select_year])
        if train.empty or select.empty:
            raise CandidateError(
                f"second_run needs rows to train on before {select_year} and rows of "
                f"{select_year} to pick settings on; the history has {len(train)} and "
                f"{len(select)}"
            )
        deviance = {
            settings: poisson_deviance(
                select["label"], fit(train, features, settings).predict(select)
            )
            for settings in self.grid
        }
        # Ties go to the first settings in the grid, the smaller model.
        chosen = min(self.grid, key=deviance.__getitem__)
        return fit(history.rows, features, chosen)


CANDIDATES: dict[str, Candidate] = {
    "second_run": SecondRun(),
    "persistence": Persistence(),
    "climatology": Climatology(),
    "zero": Zero(),
}
