"""The candidates of the improvement round, and every forecaster the fold harness can score,
registered by name in CANDIDATES.

What a candidate and a forecaster are, and the baselines, live in baselines.py, which the
harness's hash covers; this module changes from attempt to attempt.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pandas as pd

from iceberg_forecast.baselines import BASELINES, Candidate, CandidateError, Forecaster, History
from iceberg_forecast.features import feature_names, feature_rows, icedist_available
from iceberg_forecast.model import SETTINGS_GRID, Model, Settings, SqrtModel, fit, fit_sqrt
from iceberg_forecast.scoring import poisson_deviance, scorable


@dataclass(frozen=True)
class SecondRun:
    """The second run's method, on a fold's fitting years: fit on all of them but the last, pick
    settings from the grid by Poisson deviance on the last, then refit on all of them with the
    settings picked."""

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
    "sqrt": Sqrt(),
    **BASELINES,
}
