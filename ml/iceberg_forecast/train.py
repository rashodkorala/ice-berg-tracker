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
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
import sklearn

from iceberg_forecast.features import (
    cubes_by_year,
    feature_names,
    feature_rows,
    icedist_available,
    region_climatology,
)
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.model import SETTINGS_GRID, Model, Settings, fit
from iceberg_forecast.region import Week
from iceberg_forecast.scoring import DEVIANCE_FLOOR, SCORES, poisson_deviance, scorable, skill
from iceberg_forecast.split import SPLIT, SPLIT_AFTER_CHANGE, Split
from iceberg_forecast.table import Variant, read_table, table_path

logger = logging.getLogger(__name__)

DEFAULT_METRICS = Path(__file__).resolve().parents[1] / "results" / "forecast" / "metrics.json"
# Active cells: 20 or more dots in 2020 to 2024. Every run scores the same active cells.
ACTIVE_CELL_YEARS = (2020, 2021, 2022, 2023, 2024)
ACTIVE_CELL_MIN_DOTS = 20
FORECASTS = ("model", "persistence", "climatology", "zero")
BASELINES = ("persistence", "climatology", "zero")


class TableError(ValueError):
    """The table lacks a year a run needs, or has no rows for one of a run's stages."""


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
    absent = [year for year in (*split.known_years, split.score_year) if year not in cubes]
    if absent:
        raise TableError(
            f"the table has no row of {_years(absent)}, which run {run.name} needs. Fetch "
            f"{_years(absent)} with python -m iceberg_forecast.fetch --years "
            f"{_years_argument(absent)} --months 2-8, then run python -m iceberg_forecast.table"
        )
    features = feature_names(with_icedist)

    picking = feature_rows(cubes, split.known_years, climatology_years=split.train_years)
    train = picking[picking["iso_year"].isin(split.train_years) & picking["label"].notna()]
    select = scorable(picking[picking["iso_year"] == split.select_year])
    _require_rows(train, run, "train on", split.train_years, "a rate the week after")
    _require_rows(select, run, "pick settings on", (split.select_year,), _RATE_BOTH_WEEKS)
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

    scored = scorable(scoring[scoring["iso_year"] == split.score_year]).copy()
    _require_rows(scored, run, "score", (split.score_year,), _RATE_BOTH_WEEKS)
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


_RATE_BOTH_WEEKS = "a rate both that week and the week after"


def _require_rows(
    rows: pd.DataFrame, run: Run, stage: str, years: Sequence[int], need: str
) -> None:
    if rows.empty:
        raise TableError(
            f"run {run.name} has no row to {stage}: no cell-week of {_years(years)} has "
            f"{need}. Run python -m iceberg_forecast.table again; if that does not help, the "
            f"extracted months of {_years(years)} image too little of the region to use"
        )


def _years(years: Sequence[int]) -> str:
    return ", ".join(str(year) for year in years)


def _years_argument(years: Sequence[int]) -> str:
    """The fetch's `--years` value that covers `years`; the fetch skips months it has."""
    first, last = min(years), max(years)
    return str(first) if first == last else f"{first}-{last}"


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
    value = skill(model, baseline)
    return None if value is None else _round(value)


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


def train(out_dir: Path, metrics_path: Path) -> dict[str, Any]:
    started = time.monotonic()
    tables = {variant: read_table(table_path(out_dir, variant)) for variant in Variant}
    summary = read_summary(out_dir / "table" / "summary.json")
    active = find_active_cells(tables[Variant.ALL_DETECTIONS])
    with_icedist = all(icedist_available(table) for table in tables.values())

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
    # Every run is fitted before any file is written, so a run that stops leaves the models
    # and metrics of the last complete training in place.
    fitted_runs: list[FittedRun] = []
    for run in RUNS:
        try:
            fitted_runs.append(fit_run(tables[run.variant], run, active, with_icedist))
        except TableError as exc:
            raise SystemExit(f"{table_path(out_dir, run.variant)}: {exc}") from exc
        logger.info(
            "%s: picked %s, %d scored rows, %.0f s",
            run.name,
            fitted_runs[-1].chosen,
            len(fitted_runs[-1].scored),
            time.monotonic() - started,
        )

    (out_dir / "models").mkdir(parents=True, exist_ok=True)
    for fitted in fitted_runs:
        run = fitted.run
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
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    logger.info("metrics written to %s", metrics_path)
    return metrics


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
