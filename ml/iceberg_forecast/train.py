"""Fit the forecast, pick its settings on 2025 and score it once on 2026 against persistence,
climatology and zero (rules F7, F8).

    uv run python -m iceberg_forecast.train

Writes `ml/results/forecast/metrics.json` (aggregate numbers only) and each run's fitted model
under `ml/data/forecast/models/`.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import numpy.typing as npt
import pandas as pd
import pyarrow.parquet as pq
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_poisson_deviance

from iceberg_forecast.features import (
    cubes_by_year,
    feature_names,
    feature_rows,
    icedist_available,
    region_climatology,
)
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.region import Week, in_region
from iceberg_forecast.split import SPLIT, SPLIT_AFTER_CHANGE, Split
from iceberg_forecast.table import TABLE_SCHEMA, Variant

logger = logging.getLogger(__name__)

DEFAULT_METRICS = Path(__file__).resolve().parents[1] / "results" / "forecast" / "metrics.json"
# Active cells: 20 or more dots in 2020 to 2024. Every run scores the same active cells.
ACTIVE_CELL_YEARS = (2020, 2021, 2022, 2023, 2024)
ACTIVE_CELL_MIN_DOTS = 20
SEED = 0
# A forecast of exactly 0 has infinite Poisson deviance when a berg shows up, so for the
# deviance every forecaster's value is floored at this.
DEVIANCE_FLOOR = 0.01
FORECASTS = ("model", "persistence", "climatology", "zero")
BASELINES = ("persistence", "climatology", "zero")


@dataclass(frozen=True)
class Settings:
    learning_rate: float
    max_depth: int
    max_iter: int


SETTINGS_GRID = tuple(
    Settings(learning_rate, max_depth, max_iter)
    for learning_rate in (0.05, 0.1)
    for max_depth in (3, 6)
    for max_iter in (100, 300)
)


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


@dataclass(frozen=True)
class Model:
    """The fitted gradient boosting model, whose forecast is capped at the largest label among
    the rows it was fitted on: the Poisson loss's log link can run far past anything seen."""

    regressor: HistGradientBoostingRegressor
    features: tuple[str, ...]
    cap: float

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return np.minimum(self.regressor.predict(rows[list(self.features)]), self.cap)


@dataclass(frozen=True)
class Run:
    name: str
    variant: Variant
    split: Split


RUNS = (
    Run("main", Variant.ALL_DETECTIONS, SPLIT),
    Run("no_ice_edge", Variant.NO_ICE_EDGE, SPLIT),
    Run("after_detector_change", Variant.ALL_DETECTIONS, SPLIT_AFTER_CHANGE),
)


@dataclass(frozen=True)
class FittedRun:
    """What a run learned and how it scored."""

    run: Run
    selection_deviance: dict[Settings, float]
    chosen: Settings
    model: Model
    # The score year's rows with `label`, a column per forecast of FORECASTS, `active` and
    # `month` (of the label week).
    scored: pd.DataFrame
    # Scored rows whose model forecast the cap lowered.
    capped_rows: int
    climatology_fallback_rows: int
    train_rows: int
    select_rows: int
    refit_rows: int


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
    return Model(regressor=regressor, features=tuple(features), cap=float(rows["label"].max()))


def fit_run(
    table: pd.DataFrame,
    run: Run,
    active_cells: Collection[str],
    with_icedist: bool,
    grid: Sequence[Settings] = SETTINGS_GRID,
) -> FittedRun:
    """Pick settings on the select year by mean Poisson deviance, refit on the known years,
    score on the score year.

    Each stage builds its rows with climatology from the years it may know: the train years
    while picking settings, the train and select years when scoring. The score year reaches
    no training row and no choice (rule F7).
    """
    split = run.split
    cubes = cubes_by_year(table)
    features = feature_names(with_icedist)

    picking = feature_rows(cubes, split.known_years, climatology_years=split.train_years)
    train = picking[picking["iso_year"].isin(split.train_years) & picking["label"].notna()]
    select = _scorable(picking[picking["iso_year"] == split.select_year])
    selection_deviance: dict[Settings, float] = {}
    for settings in grid:
        forecast = fit(train, features, settings).predict(select)
        selection_deviance[settings] = poisson_deviance(select["label"], forecast)
    # Ties go to the first settings in the grid, the smaller model.
    chosen = min(grid, key=lambda settings: selection_deviance[settings])

    scoring = feature_rows(
        cubes, (*split.known_years, split.score_year), climatology_years=split.known_years
    )
    refit = scoring[scoring["iso_year"].isin(split.known_years) & scoring["label"].notna()]
    model = fit(refit, features, chosen)

    scored = _scorable(scoring[scoring["iso_year"] == split.score_year]).copy()
    others = [cubes[year] for year in split.known_years if year in cubes]
    region = region_climatology(cubes[split.score_year], others)
    week_index = scored["iso_week"].to_numpy() - cubes[split.score_year].first_week
    fallback = scored["climatology_rate"].isna()
    scored["model"] = model.predict(scored)
    scored["persistence"] = scored["rate"]
    # Where no known year imaged the cell in these weeks, the climatology is the region's.
    scored["climatology"] = scored["climatology_rate"].where(~fallback, region[week_index])
    scored["zero"] = 0.0
    scored["active"] = scored["cell"].isin(active_cells)
    scored["month"] = [
        Week(int(year), int(week)).plus(1).thursday.month
        for year, week in zip(scored["iso_year"], scored["iso_week"], strict=True)
    ]
    return FittedRun(
        run=run,
        selection_deviance=selection_deviance,
        chosen=chosen,
        model=model,
        scored=scored,
        capped_rows=int((model.regressor.predict(scored[features]) > model.cap).sum()),
        climatology_fallback_rows=int(fallback.sum()),
        train_rows=len(train),
        select_rows=len(select),
        refit_rows=len(refit),
    )


def find_active_cells(table: pd.DataFrame) -> set[str]:
    """The cells with 20 or more dots in 2020 to 2024."""
    early = table[table["iso_year"].isin(ACTIVE_CELL_YEARS)]
    dots = early.groupby("cell")["dots"].sum()
    return set(dots.index[dots >= ACTIVE_CELL_MIN_DOTS])


def scores(scored: pd.DataFrame) -> dict[str, Any]:
    """Each forecast's MAE, RMSE and mean Poisson deviance, and the model's skill on each score
    against each baseline, `1 - score(model) / score(baseline)`."""
    result: dict[str, Any] = {"rows": len(scored)}
    if scored.empty:
        return result
    by_forecast = {
        forecast: {name: score(scored["label"], scored[forecast]) for name, score in SCORES.items()}
        for forecast in FORECASTS
    }
    for forecast, values in by_forecast.items():
        result[forecast] = {name: _round(value) for name, value in values.items()}
    for baseline in BASELINES:
        result[f"skill_vs_{baseline}"] = {
            name: _skill(by_forecast["model"][name], by_forecast[baseline][name]) for name in SCORES
        }
    return result


def _skill(model: float, baseline: float) -> float | None:
    """None where the baseline is perfect, as no skill can be measured against it."""
    return _round(1 - model / baseline) if baseline else None


def run_metrics(fitted: FittedRun) -> dict[str, Any]:
    scored = fitted.scored
    active = scored[scored["active"]]
    return {
        "variant": fitted.run.variant.value,
        "train_years": list(fitted.run.split.train_years),
        "select_year": fitted.run.split.select_year,
        "score_year": fitted.run.split.score_year,
        "features": list(fitted.model.features),
        "settings_picked": asdict(fitted.chosen),
        "selection_poisson_deviance": [
            {**asdict(settings), "poisson_deviance": _round(deviance)}
            for settings, deviance in fitted.selection_deviance.items()
        ],
        "forecast_cap": _round(fitted.model.cap),
        "rows": {
            "train": fitted.train_rows,
            "select": fitted.select_rows,
            "refit": fitted.refit_rows,
            "scored": len(scored),
            "scored_active": len(active),
            "scored_capped": fitted.capped_rows,
            "climatology_from_region": fitted.climatology_fallback_rows,
        },
        "scores": {"all_rows": scores(scored), "active_cells": scores(active)},
        "scores_by_month": {
            "all_rows": {
                str(month): scores(rows) for month, rows in scored.groupby("month", sort=True)
            },
            "active_cells": {
                str(month): scores(rows) for month, rows in active.groupby("month", sort=True)
            },
        },
    }


def read_table(path: Path) -> pd.DataFrame:
    """The cell-week table, checked where it enters: the columns of TABLE_SCHEMA and only
    cells of the forecast region, which a table built before the corner was cut does not
    have."""
    try:
        table = pq.read_table(path)
    except OSError as exc:
        raise SystemExit(
            f"Cannot read {path}: {exc}. Run python -m iceberg_forecast.table first"
        ) from exc
    missing = [name for name in TABLE_SCHEMA.names if name not in table.column_names]
    if missing:
        raise SystemExit(f"{path} has no {', '.join(missing)} column")
    rows = table.select(TABLE_SCHEMA.names).cast(TABLE_SCHEMA).to_pandas()
    outside = ~in_region(rows["cell_lat"], rows["cell_lon"])
    if outside.any():
        raise SystemExit(
            f"{path} has {int(outside.sum())} rows of cells outside the forecast region. "
            "Run python -m iceberg_forecast.table again"
        )
    return rows


def model_path(out_dir: Path, run_name: str) -> Path:
    return out_dir / "models" / f"{run_name}.joblib"


def table_path(out_dir: Path, variant: Variant) -> Path:
    return out_dir / "table" / f"cell_weeks_{variant}.parquet"


def train(out_dir: Path, metrics_path: Path) -> dict[str, Any]:
    started = time.monotonic()
    tables = {variant: read_table(table_path(out_dir, variant)) for variant in Variant}
    active = find_active_cells(tables[Variant.ALL_DETECTIONS])
    with_icedist = all(icedist_available(table) for table in tables.values())
    summary = json.loads((out_dir / "table" / "summary.json").read_text())

    metrics: dict[str, Any] = {
        "spec": "docs/plans/2026-12-16-density-forecast.md",
        "icedist_features": "used" if with_icedist else "left out: a year has no icedist_km",
        "settings_grid": [asdict(settings) for settings in SETTINGS_GRID],
        "baselines": list(BASELINES),
        "score_names": list(SCORES),
        "deviance_floor": DEVIANCE_FLOOR,
        "active_cells": {
            "years": list(ACTIVE_CELL_YEARS),
            "min_dots": ACTIVE_CELL_MIN_DOTS,
            "cells": len(active),
        },
        "runs": {},
        "per_year": {
            variant: summary["variants"][variant]["per_year"] for variant in summary["variants"]
        },
        "table": {key: value for key, value in summary.items() if key != "variants"},
    }
    (out_dir / "models").mkdir(parents=True, exist_ok=True)
    for run in RUNS:
        fitted = fit_run(tables[run.variant], run, active, with_icedist)
        metrics["runs"][run.name] = run_metrics(fitted)
        joblib.dump(
            {
                "model": fitted.model,
                "run": run.name,
                "variant": run.variant.value,
                "known_years": list(run.split.known_years),
                "settings": asdict(fitted.chosen),
                "sklearn_version": sklearn.__version__,
            },
            model_path(out_dir, run.name),
        )
        logger.info(
            "%s: picked %s, %d scored rows, %.0f s",
            run.name,
            fitted.chosen,
            len(fitted.scored),
            time.monotonic() - started,
        )
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    logger.info("metrics written to %s", metrics_path)
    return metrics


def _scorable(rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with a label whose rate this week is known (rule F8)."""
    return rows[rows["label"].notna() & rows["rate"].notna()]


def _round(value: float) -> float:
    return round(float(value), 4)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="default: ml/data/forecast")
    parser.add_argument(
        "--metrics",
        type=Path,
        default=DEFAULT_METRICS,
        help="default: ml/results/forecast/metrics.json",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    train(args.out, args.metrics)


if __name__ == "__main__":
    main()
