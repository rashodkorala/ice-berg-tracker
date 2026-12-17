"""Fit the forecast on the years before the year it scores, and score it once on that year
against persistence, climatology, zero and shrunk persistence (rules F7, F8).

    uv run python -m iceberg_forecast.train [--score-year 2026] [--out <folder>]

The forecast is the procedure the improvement round of docs/plans/2026-12-16-density-forecast.md
ended on, shrunk persistence, and each run fits and scores it with the fold harness's
fit_and_forecast, as the round's folds did. The table is read only up to the year scored, so
`--score-year 2025 --out <folder>` rehearses the command on 2020 to 2025.

Writes metrics.json (aggregate numbers only) and each run's fitted forecaster: to
`ml/results/forecast/metrics.json` and `ml/data/forecast/models/`, or with `--out`, to
`<folder>/metrics.json` and `<folder>/models/`.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from iceberg_forecast.candidates import (
    CANDIDATES,
    MIN_FITTING_YEARS,
    CandidateError,
    ShrunkPersistence,
    ShrunkPersistenceForecast,
    chosen,
    shown_for_absolute_error,
)
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.folds import (
    BASELINES,
    LAST_YEAR,
    Fold,
    FoldError,
    ForecastError,
    fit_and_forecast,
    report,
    score_folds,
)
from iceberg_forecast.region import Week
from iceberg_forecast.scoring import DEVIANCE_FLOOR, SCORES, skill
from iceberg_forecast.table import Variant, read_table, table_path

logger = logging.getLogger(__name__)

DEFAULT_METRICS = Path(__file__).resolve().parents[1] / "results" / "forecast" / "metrics.json"
DEFAULT_SCORE_YEAR = 2026
# Active cells: 20 or more dots in 2020 to 2024. Every run scores the same active cells.
ACTIVE_CELL_YEARS = (2020, 2021, 2022, 2023, 2024)
ACTIVE_CELL_MIN_DOTS = 20
# The round's result, and the forecaster its fit returns, which predict loads.
PROCEDURE_NAME = "shrunk_persistence"
PROCEDURE = ShrunkPersistence()
FORECASTER = ShrunkPersistenceForecast
# The forecast is the "model" column beside the baselines' columns.
MODEL = "model"
FORECASTS = (MODEL, *BASELINES)
# The model's forecast read for absolute error: every value below its threshold shown as 0.
ZERO_SHOWN = "model_zero_shown"


class TableError(ValueError):
    """The table lacks a year a run needs, or has no rows for one of a run's stages."""


class ForecasterFault(RuntimeError):
    """The procedure or a baseline forecast unusable values: a fault of the forecaster's code,
    not of the table."""


@dataclass(frozen=True)
class Run:
    name: str
    variant: Variant
    # The run fits on every year from this one to the year before the one it scores.
    first_year: int

    def fitting_years(self, score_year: int) -> tuple[int, ...]:
        return tuple(range(self.first_year, score_year))


RUNS = (
    Run("main", Variant.ALL_DETECTIONS, 2020),
    Run("no_ice_edge", Variant.NO_ICE_EDGE, 2020),
    # The years after the detector change of 30 November 2023 only.
    Run("after_detector_change", Variant.ALL_DETECTIONS, 2024),
)
MAIN = RUNS[0]


@dataclass(frozen=True)
class FittedRun:
    """What a run fitted and how it scored."""

    run: Run
    fold: Fold
    forecaster: ShrunkPersistenceForecast
    rows_fitted: int
    # The score year's rows rule F8 scores, with `label`, a column per forecast of FORECASTS,
    # ZERO_SHOWN, `active` and `month` (of the label week).
    scored: pd.DataFrame


def fit_run(
    table: pd.DataFrame, run: Run, score_year: int, active_cells: Collection[str]
) -> FittedRun:
    """Fit the procedure on the run's years before `score_year` and score it on `score_year`,
    with the fold harness's fit_and_forecast: nothing of the score year reaches the fit
    (rule F7), and the forecast and every baseline are scored on the same rows (rule F8)."""
    fold = Fold(run.fitting_years(score_year), score_year)
    present = set(table["iso_year"].unique())
    absent = [year for year in fold.years if year not in present]
    if absent:
        raise TableError(
            f"the table has no row of {_years(absent)}, which run {run.name} needs. Fetch "
            f"{_years(absent)} with python -m iceberg_forecast.fetch --years "
            f"{_years_argument(absent)} --months 2-8, then run python -m iceberg_forecast.table"
        )
    forecasters = {MODEL: PROCEDURE} | {name: CANDIDATES[name] for name in BASELINES}
    try:
        forecasts = fit_and_forecast(table, fold, forecasters)
    except ForecastError as exc:
        raise ForecasterFault(
            f"run {run.name}, fitted on {_years(fold.fitting_years)} to score {score_year}: "
            f"{exc}. The forecaster's code is at fault, not the table; fix it and run train again"
        ) from exc
    except (FoldError, CandidateError) as exc:
        raise TableError(
            f"run {run.name} cannot fit on {_years(fold.fitting_years)} and score "
            f"{score_year}: {exc}. Run python -m iceberg_forecast.table again; if that does not "
            "help, the extracted months of those years image too little of the region to use"
        ) from exc

    forecaster = forecasts.fitted[MODEL]
    if not isinstance(forecaster, FORECASTER):
        raise TypeError(f"{PROCEDURE_NAME} fitted a {type(forecaster).__name__}")
    scored = forecasts.scored
    scored[ZERO_SHOWN] = shown_for_absolute_error(scored[MODEL].to_numpy(), forecaster.zero_below)
    scored["active"] = scored["cell"].isin(active_cells)
    scored["month"] = [
        Week(int(year), int(week)).plus(1).thursday.month
        for year, week in zip(scored["iso_year"], scored["iso_week"], strict=True)
    ]
    return FittedRun(
        run=run,
        fold=fold,
        forecaster=forecaster,
        rows_fitted=forecasts.rows_fitted,
        scored=scored,
    )


def _years(years: Sequence[int]) -> str:
    return ", ".join(str(year) for year in years)


def _years_argument(years: Sequence[int]) -> str:
    """The fetch's `--years` value that covers `years`; the fetch skips months it has."""
    first, last = min(years), max(years)
    return str(first) if first == last else f"{first}-{last}"


def runs_for(score_year: int) -> tuple[list[Run], dict[str, str]]:
    """The runs that can score `score_year`, and why each other one cannot: the procedure
    leaves one fitting year out, so a run needs MIN_FITTING_YEARS of them. The main run must
    be among them."""
    runs, left_out = [], {}
    for run in RUNS:
        years = run.fitting_years(score_year)
        if len(years) >= MIN_FITTING_YEARS:
            runs.append(run)
        else:
            left_out[run.name] = (
                f"it fits on the years from {run.first_year} to the one before {score_year}, "
                f"{_years(years) or 'none'}, and {PROCEDURE_NAME} needs {MIN_FITTING_YEARS}"
            )
    if MAIN not in runs:
        raise SystemExit(f"Cannot score {score_year}: run {MAIN.name} {left_out[MAIN.name]}")
    return runs, left_out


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
            name: _skill(by_forecast[MODEL][name], by_forecast[baseline][name]) for name in SCORES
        }
    return result


def reading_scores(scored: pd.DataFrame) -> dict[str, Any]:
    """The scores of the model's absolute-error reading."""
    result: dict[str, Any] = {"rows": len(scored)}
    if scored.empty:
        return result
    return result | {
        name: _round(score(scored["label"], scored[ZERO_SHOWN])) for name, score in SCORES.items()
    }


def _skill(model: float, baseline: float) -> float | None:
    value = skill(model, baseline)
    return None if value is None else _round(value)


def run_metrics(fitted: FittedRun) -> dict[str, Any]:
    scored = fitted.scored
    active = scored[scored["active"]]
    return {
        "variant": fitted.run.variant.value,
        "procedure": PROCEDURE_NAME,
        "fitting_years": list(fitted.fold.fitting_years),
        "score_year": fitted.fold.scored_year,
        "settings_chosen": chosen(fitted.forecaster),
        "rows": {
            "fitted": fitted.rows_fitted,
            "scored": len(scored),
            "scored_active": len(active),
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
        "absolute_error_reading": {
            "name": "the model's forecast with every value below zero_below shown as 0, the "
            "threshold chosen on the fitting years by MAE; not part of the round's metric",
            "zero_below": _round(fitted.forecaster.zero_below),
            "all_rows": reading_scores(scored),
            "active_cells": reading_scores(active),
        },
    }


def round_results(path: Path, table: pd.DataFrame) -> dict[str, Any]:
    """The procedure on the round's three folds of the all-detections table, as the fold harness
    scores it, with the harness's digest."""
    through_last = table[table["iso_year"] <= LAST_YEAR]
    results = score_folds(through_last, PROCEDURE)
    run = report(PROCEDURE_NAME, path, through_last, results)
    if run["errors"]:
        raise SystemExit(
            f"{run['errors']} of the round's folds failed on {path}: "
            + "; ".join(fold["error"] for fold in run["folds"] if fold["error"])
        )
    # The table's path is the machine's, and metrics.json is committed.
    return {key: value for key, value in run.items() if key != "table"}


def through(by_year: dict[str, Any], score_year: int) -> dict[str, Any]:
    """The entries of a summary keyed by year, up to the year scored."""
    return {year: value for year, value in by_year.items() if int(year) <= score_year}


def model_path(out_dir: Path, run_name: str) -> Path:
    return out_dir / "models" / f"{run_name}.joblib"


def read_summary(path: Path) -> dict[str, Any]:
    """The table's summary, checked where it enters: it must hold a per-year summary of each
    variant."""
    try:
        summary = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(
            f"Cannot read {path}: {exc}. Run python -m iceberg_forecast.table first"
        ) from exc
    variants = summary.get("variants") if isinstance(summary, dict) else None
    if not isinstance(variants, dict) or any(
        "per_year" not in variants.get(variant, {}) for variant in Variant
    ):
        raise SystemExit(
            f"{path} has no per-year summary of each variant. "
            "Run python -m iceberg_forecast.table again"
        )
    return summary


@dataclass(frozen=True)
class Destination:
    """Where a training writes: each run's forecaster under `models_root`/models, and the
    metrics."""

    models_root: Path
    metrics: Path

    @classmethod
    def of(cls, out: Path | None) -> Destination:
        if out is None:
            return cls(models_root=DEFAULT_OUT, metrics=DEFAULT_METRICS)
        return cls(models_root=out, metrics=out / "metrics.json")


def train(data_dir: Path, destination: Destination, score_year: int) -> dict[str, Any]:
    started = time.monotonic()
    runs, left_out = runs_for(score_year)
    paths = {variant: table_path(data_dir, variant) for variant in Variant}
    tables = {variant: read_table(path, last_year=score_year) for variant, path in paths.items()}
    summary = read_summary(data_dir / "table" / "summary.json")
    active = find_active_cells(tables[Variant.ALL_DETECTIONS])

    # Every run is fitted before any file is written, so a run that stops leaves the models
    # and metrics of the last complete training in place.
    fitted_runs: list[FittedRun] = []
    for run in runs:
        try:
            fitted_runs.append(fit_run(tables[run.variant], run, score_year, active))
        except TableError as exc:
            raise SystemExit(f"{paths[run.variant]}: {exc}") from exc
        except ForecasterFault as exc:
            raise SystemExit(str(exc)) from exc
        logger.info(
            "%s: chose %s, %d scored rows, %.0f s",
            run.name,
            chosen(fitted_runs[-1].forecaster),
            len(fitted_runs[-1].scored),
            time.monotonic() - started,
        )

    metrics: dict[str, Any] = {
        "spec": "docs/plans/2026-12-16-density-forecast.md",
        "score_year": score_year,
        "procedure": {
            "name": PROCEDURE_NAME,
            "description": "a x this week's rate + (1 - a) x the climatology, with the weight a "
            "chosen leave one year out over the fitting years by squared error; no model",
        },
        "baselines": list(BASELINES),
        "score_names": list(SCORES),
        "deviance_floor": DEVIANCE_FLOOR,
        "active_cells": {
            "years": list(ACTIVE_CELL_YEARS),
            "min_dots": ACTIVE_CELL_MIN_DOTS,
            "cells": len(active),
        },
        "runs": {},
        "runs_left_out": left_out,
        # Scored after the runs, so a year the table lacks stops train with the runs' message,
        # which says how to fetch it.
        "round": round_results(paths[Variant.ALL_DETECTIONS], tables[Variant.ALL_DETECTIONS]),
        "per_year": {
            variant: through(summary["variants"][variant]["per_year"], score_year)
            for variant in summary["variants"]
        },
        "table": {key: value for key, value in summary.items() if key != "variants"}
        | {"windows": through(summary.get("windows", {}), score_year)},
    }
    for name, reason in left_out.items():
        logger.warning("%s left out: %s", name, reason)

    for fitted in fitted_runs:
        run = fitted.run
        metrics["runs"][run.name] = run_metrics(fitted)
        path = model_path(destination.models_root, run.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "model": fitted.forecaster,
                "procedure": PROCEDURE_NAME,
                "run": run.name,
                "variant": run.variant.value,
                "known_years": list(fitted.fold.fitting_years),
                "score_year": score_year,
                "settings": chosen(fitted.forecaster),
            },
            path,
        )
    destination.metrics.parent.mkdir(parents=True, exist_ok=True)
    destination.metrics.write_text(json.dumps(metrics, indent=2) + "\n")
    logger.info("metrics written to %s", destination.metrics)
    return metrics


def _round(value: float) -> float:
    return round(float(value), 4)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_OUT,
        help="the folder the table step wrote to; default: ml/data/forecast",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="write metrics.json and models/ here; default: ml/results/forecast/metrics.json "
        "and ml/data/forecast/models/",
    )
    parser.add_argument(
        "--score-year",
        type=int,
        default=DEFAULT_SCORE_YEAR,
        help=f"the year to score, fitting on the years before it; default: {DEFAULT_SCORE_YEAR}",
    )
    args = parser.parse_args(argv)
    if args.score_year != DEFAULT_SCORE_YEAR and args.out is None:
        parser.error(
            f"scoring {args.score_year} would overwrite the results of {DEFAULT_SCORE_YEAR}; "
            "pass --out for a rehearsal"
        )
    return args


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    train(args.data, Destination.of(args.out), args.score_year)


if __name__ == "__main__":
    main()
