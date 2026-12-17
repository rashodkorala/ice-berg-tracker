"""The forecasters the fold harness compares, registered by name in CANDIDATES.

A candidate is fitted on a History: the table rows of a fold's fitting years and nothing else.
The forecaster it returns is then asked for one week at a time, in week order, with each row's
features and without its label, so a forecast for week `t` can use nothing from a later week
of the year it forecasts. Every fitted forecaster can be saved with joblib.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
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
from iceberg_forecast.model import SETTINGS_GRID, Model, Settings, SqrtModel, fit, fit_sqrt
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
class ShrunkPersistenceForecast:
    """This week's rate pulled toward the climatology: `weight × rate + (1 - weight) ×
    climatology`."""

    weight: float
    climatology: ClimatologyForecast

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        rate = rows["rate"].to_numpy(dtype=np.float64)
        return self.weight * rate + (1 - self.weight) * self.climatology.predict(rows)

    def chosen(self) -> dict[str, Any]:
        return {"weight": self.weight}


class ShrunkPersistence:
    """Persistence pulled toward the climatology, with no model: a weekly count is noisy, so
    pulling it toward the cell's usual value should cut the big misses.

    The weight is chosen leave one year out over the fitting years: each fitting year's rows are
    forecast with a climatology from the other fitting years, and the weight is the one with the
    least squared error over all of them.
    """

    def fit(self, history: History) -> ShrunkPersistenceForecast:
        rows = leave_one_year_out_climatology(history)
        return ShrunkPersistenceForecast(
            weight=shrink_weight(rows["label"], rows["rate"], rows["climatology"]),
            climatology=Climatology().fit(history),
        )


# Leaving one fitting year out needs two of them.
MIN_FITTING_YEARS = 2


def leave_one_year_out_climatology(history: History) -> pd.DataFrame:
    """The fitting years' rows that a forecast is scored on (rule F8), each with `climatology`,
    the climatology baseline from the other fitting years; rows it cannot be had for are left
    out."""
    if len(history.years) < MIN_FITTING_YEARS:
        raise CandidateError(
            f"a climatology from other fitting years needs two of them; the history has "
            f"{list(history.years)}"
        )
    rows = scorable(history.rows)
    parts = []
    for year in history.years:
        own = rows[rows["iso_year"] == year]
        others = [history.cubes[other] for other in history.years if other != year]
        parts.append(own.assign(climatology=climatology_forecast(own, others)))
    with_climatology = pd.concat(parts)
    with_climatology = with_climatology[with_climatology["climatology"].notna()]
    if with_climatology.empty:
        raise CandidateError(f"no row of {list(history.years)} has a climatology to choose on")
    return with_climatology


def shrink_weight(label: pd.Series, persistence: pd.Series, climatology: pd.Series) -> float:
    """The weight `a` in [0, 1] whose forecast `a × persistence + (1 - a) × climatology` has the
    least squared error. The error is a parabola in `a`, so the best weight in [0, 1] is its
    lowest point clipped to that range."""
    gap = (persistence - climatology).to_numpy(dtype=np.float64)
    spread = float(np.sum(gap**2))
    if spread == 0:
        # The two forecasts agree on every row, so every weight forecasts the same.
        return 1.0
    pull = float(np.sum((label - climatology).to_numpy(dtype=np.float64) * gap))
    return float(np.clip(pull / spread, 0.0, 1.0))


@dataclass(frozen=True)
class SecondRun:
    """The method train runs since the second run, on a fold's fitting years: fit on all of them
    but the last, pick settings from the grid by Poisson deviance on the last, then refit on all
    of them with the settings picked."""

    grid: Sequence[Settings] = SETTINGS_GRID

    def fit(self, history: History) -> Model:
        return pick_and_refit(history, self.grid, fit, "second_run")


def pick_and_refit[M: Forecaster](
    history: History,
    grid: Sequence[Settings],
    fit_with: Callable[[pd.DataFrame, Sequence[str], Settings], M],
    name: str,
) -> M:
    """Fit on all the fitting years but the last, pick settings from the grid by Poisson
    deviance on the last, then refit on all of them with the settings picked."""
    *train_years, select_year = history.years
    features = feature_names(icedist_available(history.table))
    picking = feature_rows(history.cubes, history.years, climatology_years=train_years)
    train = picking[picking["iso_year"].isin(train_years) & picking["label"].notna()]
    select = scorable(picking[picking["iso_year"] == select_year])
    if train.empty or select.empty:
        raise CandidateError(
            f"{name} needs rows to train on before {select_year} and rows of {select_year} to "
            f"pick settings on; the history has {len(train)} and {len(select)}"
        )
    deviance = {
        settings: poisson_deviance(
            select["label"], fit_with(train, features, settings).predict(select)
        )
        for settings in grid
    }
    # Ties go to the first settings in the grid, the smaller model.
    chosen = min(grid, key=deviance.__getitem__)
    return fit_with(history.rows, features, chosen)


@dataclass(frozen=True)
class Sqrt:
    """Fits the square root of the label with squared error and squares the forecast back: the
    label's long tail dominates a fit on its own scale. Settings are picked and the model
    refitted as second_run does."""

    grid: Sequence[Settings] = SETTINGS_GRID

    def fit(self, history: History) -> SqrtModel:
        return pick_and_refit(history, self.grid, fit_sqrt, "sqrt")


CANDIDATES: dict[str, Candidate] = {
    "second_run": SecondRun(),
    "persistence": Persistence(),
    "climatology": Climatology(),
    "zero": Zero(),
    "shrunk_persistence": ShrunkPersistence(),
    "sqrt": Sqrt(),
}
