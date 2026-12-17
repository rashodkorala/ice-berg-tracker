"""Score a candidate forecaster on three folds of the years before 2026, against persistence,
climatology, zero and shrunk persistence: the measuring harness of the improvement round in
docs/plans/2026-12-16-density-forecast.md.

    uv run python -m iceberg_forecast.folds --candidate <name> [--against <name>] [--json <path>]

Each fold scores one year with forecasters fitted on all the years before it: 2023 fitted on
2020 to 2022, 2024 on 2020 to 2023 and 2025 on 2020 to 2024. 2026 is kept for one final
scoring: the table is read without any row of a year after 2025, and a fold that fits or scores
such a year is refused.

The metric is the mean over the folds of the candidate's RMSE skill against persistence, higher
is better. The gate is the candidate's Poisson deviance below persistence's in every fold.

With `--against`, a second method is scored on the same rows, and the run adds the difference
in the metric between the two and its paired noise: the standard deviation of that difference
over resamples of the scored weeks within each fold, the same resamples for both.

Every run records a digest of the table it read and of the harness code that ran.

A candidate with an absolute-error reading (candidates.ReadForAbsoluteError) is also scored
with every value below its threshold shown as 0, beside its plain forecast; that reading never
counts toward the metric or the gate.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from iceberg_forecast.candidates import (
    CANDIDATES,
    Candidate,
    Forecaster,
    History,
    absolute_error_threshold,
    chosen,
    shown_for_absolute_error,
)
from iceberg_forecast.features import cubes_by_year, feature_rows
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.scoring import SCORES, scorable, skill
from iceberg_forecast.table import Variant, read_table, table_path

logger = logging.getLogger(__name__)

# The last year the harness reads, fits or scores.
LAST_YEAR = 2025
# Shrunk persistence was the round's first attempt; whatever happened to it as a candidate, the
# spec makes it a baseline every later candidate is scored against.
BASELINES = ("persistence", "climatology", "zero", "shrunk_persistence")
# The keys among the forecasts of a fold of the candidate and of the method it is compared
# with, which no baseline's name can take.
CANDIDATE = "candidate"
AGAINST = "against"
# The columns of the scored year's rows that no forecaster sees.
LABEL_COLUMNS = ("label", "label_looks")
# The paired noise draws each fold's scored weeks with replacement this many times.
RESAMPLES = 2000
RESAMPLE_SEED = 0
# The code every run records a hash of: what reads the table, builds its rows, scores them and
# runs the folds. The candidates are not part of it; they change from attempt to attempt.
HARNESS_FILES = tuple(
    Path(__file__).with_name(name) for name in ("folds.py", "scoring.py", "features.py", "table.py")
)


@dataclass(frozen=True)
class Fold:
    """Score `scored_year` with forecasters fitted on `fitting_years`, every one before it."""

    fitting_years: tuple[int, ...]
    scored_year: int

    def __post_init__(self) -> None:
        years = self.fitting_years
        if not years or list(years) != sorted(set(years)) or years[-1] >= self.scored_year:
            raise ValueError(
                "a fold fits on distinct years in order, each before the year it scores, "
                f"not on {list(years)} for {self.scored_year}"
            )

    @property
    def years(self) -> tuple[int, ...]:
        return (*self.fitting_years, self.scored_year)

    def __str__(self) -> str:
        return f"{self.scored_year}, fitted on {_span(self.fitting_years)}"


FOLDS = (
    Fold((2020, 2021, 2022), 2023),
    Fold((2020, 2021, 2022, 2023), 2024),
    Fold((2020, 2021, 2022, 2023, 2024), 2025),
)


class HarnessError(ValueError):
    """A fold names a year after LAST_YEAR."""


class FoldError(ValueError):
    """A fold cannot be scored: the table lacks one of its years or rows to score."""


class ForecastError(FoldError):
    """A forecaster's forecasts are unusable: the wrong number of them, or NaN, infinite or
    below 0. A fault of the forecaster, not of the table."""


@dataclass(frozen=True)
class FoldForecasts:
    """What a fold fitted and forecast."""

    fold: Fold
    fitted: dict[str, Forecaster]
    # The rows of the fitting years with a label (rule F6): the rows a model fits on.
    rows_fitted: int
    # The scored year's rows rule F8 scores, with `label` and a column per forecaster.
    scored: pd.DataFrame


def fit_and_forecast(
    table: pd.DataFrame, fold: Fold, candidates: Mapping[str, Candidate]
) -> FoldForecasts:
    """Fit each candidate on the fold's fitting years and forecast the scored year with it, one
    week at a time.

    Only the rows of the fold's years are taken from `table`. Each candidate is fitted on its
    own copy of the fitting years' History, so nothing of the scored year and nothing another
    candidate does reaches a fit. The scored year's rows take their climatology from the
    fitting years (rule F7), and every forecaster is scored on the same rows (rule F8). The
    final fit on 2020 to 2025 takes this same path.
    """
    cubes = cubes_by_year(table[table["iso_year"].isin(fold.years)])
    absent = [year for year in fold.years if year not in cubes]
    if absent:
        raise FoldError(f"the table has no row of {_span(absent)}, which fold {fold} needs")
    rows = feature_rows(cubes, [fold.scored_year], climatology_years=fold.fitting_years)
    history = _history(table, fold.fitting_years)
    fitted = {name: candidate.fit(copy.deepcopy(history)) for name, candidate in candidates.items()}

    visible = rows.drop(columns=list(LABEL_COLUMNS))
    scored = scorable(rows)[["iso_year", "iso_week", "cell", "rate", "label"]].copy()
    if scored.empty:
        raise FoldError(f"no row of {fold.scored_year} has a rate both that week and the next")
    at = rows.index.get_indexer(scored.index)
    for name, forecaster in fitted.items():
        values = _forecast_week_by_week(name, forecaster, visible)[at]
        unusable = ~np.isfinite(values) | (values < 0)
        if unusable.any():
            raise ForecastError(
                f"{name} forecast {int(unusable.sum())} of the {len(values)} scored rows of "
                f"{fold.scored_year} as NaN, infinite or below 0"
            )
        scored[name] = values
    return FoldForecasts(fold=fold, fitted=fitted, rows_fitted=len(history.rows), scored=scored)


def _history(table: pd.DataFrame, years: tuple[int, ...]) -> History:
    fitting = table[table["iso_year"].isin(years)]
    cubes = cubes_by_year(fitting)
    rows = feature_rows(cubes, years, climatology_years=years)
    return History(years=years, table=fitting, cubes=cubes, rows=rows[rows["label"].notna()])


def _forecast_week_by_week(
    name: str, forecaster: Forecaster, rows: pd.DataFrame
) -> npt.NDArray[np.float64]:
    """The forecaster's forecast for every row, asked for one week's rows at a time, in week
    order, so no forecast can draw on a later week."""
    forecast = np.full(len(rows), np.nan)
    weeks = rows["iso_week"].to_numpy()
    for week in np.unique(weeks):
        at = np.flatnonzero(weeks == week)
        values = np.asarray(forecaster.predict(rows.iloc[at]), dtype=np.float64)
        if values.shape != at.shape:
            raise ForecastError(
                f"{name} returned {values.size} forecasts for the {at.size} rows of week {week}"
            )
        forecast[at] = values
    return forecast


@dataclass(frozen=True)
class PairedFold:
    """The candidate and the method it is compared with, on the same rows of a fold."""

    against_rmse_skill: float | None
    # Per resample of the fold's scored weeks, the candidate's RMSE skill against persistence
    # minus the other method's; NaN in a resample where persistence has no error.
    resampled_difference: npt.NDArray[np.float64]


@dataclass(frozen=True)
class FoldScore:
    fold: Fold
    rows_fitted: int
    rows_scored: int
    # Per forecaster, CANDIDATE, AGAINST when given and each baseline, per score of SCORES.
    scores: dict[str, dict[str, float]]
    # The candidate's skill per baseline, per score of SCORES.
    skill: dict[str, dict[str, float | None]]
    # The settings each forecaster that chooses any chose from the fitting years.
    chosen: dict[str, dict[str, Any]]
    # Given `against`.
    paired: PairedFold | None
    # The candidate's absolute-error reading: its threshold and the reading's scores, per score
    # of SCORES; None for a candidate without one.
    absolute_error_reading: dict[str, Any] | None


@dataclass(frozen=True)
class FoldFailure:
    fold: Fold
    error: str


def refuse_years_after_the_last(fold: Fold) -> None:
    late = [year for year in fold.years if year > LAST_YEAR]
    if late:
        raise HarnessError(
            f"fold {fold} uses {_span(late)}, after {LAST_YEAR}, the last year the harness "
            "may read: 2026 is scored once, at the end of the round"
        )


def score_fold(
    table: pd.DataFrame, fold: Fold, candidate: Candidate, against: Candidate | None = None
) -> FoldScore:
    """The candidate's and each baseline's scores on the fold, and the candidate's skill; given
    `against`, its scores too and the paired difference in RMSE skill."""
    refuse_years_after_the_last(fold)
    compared = {CANDIDATE: candidate} | ({} if against is None else {AGAINST: against})
    forecasters = compared | {name: CANDIDATES[name] for name in BASELINES}
    forecasts = fit_and_forecast(table, fold, forecasters)
    scored = forecasts.scored
    scores = {
        name: {score: measure(scored["label"], scored[name]) for score, measure in SCORES.items()}
        for name in forecasters
    }
    choices = {name: chosen(forecaster) for name, forecaster in forecasts.fitted.items()}
    return FoldScore(
        fold=fold,
        rows_fitted=forecasts.rows_fitted,
        rows_scored=len(scored),
        scores=scores,
        skill={
            baseline: {
                score: skill(scores[CANDIDATE][score], scores[baseline][score]) for score in SCORES
            }
            for baseline in BASELINES
        },
        chosen={name: settings for name, settings in choices.items() if settings},
        paired=None
        if against is None
        else PairedFold(
            against_rmse_skill=skill(scores[AGAINST]["rmse"], scores["persistence"]["rmse"]),
            resampled_difference=_resampled_rmse_skill_difference(fold, scored),
        ),
        absolute_error_reading=_absolute_error_reading(forecasts.fitted[CANDIDATE], scored),
    )


def _absolute_error_reading(candidate: Forecaster, scored: pd.DataFrame) -> dict[str, Any] | None:
    zero_below = absolute_error_threshold(candidate)
    if zero_below is None:
        return None
    reading = shown_for_absolute_error(scored[CANDIDATE].to_numpy(), zero_below)
    return {
        "zero_below": zero_below,
        "scores": {score: measure(scored["label"], reading) for score, measure in SCORES.items()},
    }


def week_resamples(fold: Fold, weeks: int) -> npt.NDArray[np.int64]:
    """RESAMPLES draws of a fold's `weeks` scored weeks with replacement, each draw as how many
    times it took each week. They depend on the fold alone, so every method a fold scores is
    resampled alike."""
    random = np.random.default_rng([RESAMPLE_SEED, fold.scored_year])
    return random.multinomial(weeks, np.full(weeks, 1 / weeks), size=RESAMPLES)


def _resampled_rmse_skill_difference(fold: Fold, scored: pd.DataFrame) -> npt.NDArray[np.float64]:
    counts = week_resamples(fold, scored["iso_week"].nunique())
    candidate, against, persistence = (
        _resampled_rmse(scored, name, counts) for name in (CANDIDATE, AGAINST, "persistence")
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        difference = (1 - candidate / persistence) - (1 - against / persistence)
    return np.where(persistence > 0, difference, np.nan)


def _resampled_rmse(
    scored: pd.DataFrame, name: str, counts: npt.NDArray[np.int64]
) -> npt.NDArray[np.float64]:
    """The RMSE of forecaster `name` in each resample, where each scored row counts as often as
    its week was drawn."""
    squared_error = (scored[name] - scored["label"]) ** 2
    by_week = squared_error.groupby(scored["iso_week"], sort=True).agg(["sum", "count"])
    return np.sqrt((counts @ by_week["sum"].to_numpy()) / (counts @ by_week["count"].to_numpy()))


def score_folds(
    table: pd.DataFrame,
    candidate: Candidate,
    folds: Sequence[Fold] = FOLDS,
    against: Candidate | None = None,
) -> list[FoldScore | FoldFailure]:
    """Each fold's scores, or why it failed. A fold that names a year after LAST_YEAR stops the
    run before any fold is fitted; a fold that fails otherwise is recorded and the next runs."""
    for fold in folds:
        refuse_years_after_the_last(fold)
    results: list[FoldScore | FoldFailure] = []
    for fold in folds:
        started = time.monotonic()
        try:
            results.append(score_fold(table, fold, candidate, against))
        # A candidate is code the harness does not own and can fail in any way; the failure is
        # recorded with its message, counted, and makes the command exit non-zero.
        except Exception as exc:
            logger.exception("fold %s failed", fold)
            results.append(FoldFailure(fold=fold, error=f"{type(exc).__name__}: {exc}"))
        logger.info("fold %s in %.0f s", fold, time.monotonic() - started)
    return results


def report(
    candidate_name: str,
    path: Path,
    table: pd.DataFrame,
    results: Sequence[FoldScore | FoldFailure],
    against_name: str | None = None,
) -> dict[str, Any]:
    """The run as JSON: every fold, the mean over folds, the metric and the gate, and given
    `against_name`, the comparison with that method. The mean, the metric, the gate and the
    comparison's totals are null unless every fold was scored."""
    scored = [result for result in results if isinstance(result, FoldScore)]
    failed = [result for result in results if isinstance(result, FoldFailure)]
    complete = bool(scored) and not failed
    rmse_skill = {str(r.fold.scored_year): r.skill["persistence"]["rmse"] for r in scored}
    below = {
        str(r.fold.scored_year): r.scores[CANDIDATE]["poisson_deviance"]
        < r.scores["persistence"]["poisson_deviance"]
        for r in scored
    }
    return {
        "candidate": candidate_name,
        "against": against_name,
        "table": str(path),
        "years_read": sorted(int(year) for year in table["iso_year"].unique()),
        "table_rows": len(table),
        "table_digest": _digest(table),
        "harness_digest": harness_digest(),
        "baselines": list(BASELINES),
        "folds": [_fold_json(result) for result in results],
        "mean_over_folds": _mean_over_folds(scored) if complete else None,
        "metric": {
            "name": "mean over the folds of the candidate's RMSE skill against persistence",
            "value": _mean(list(rmse_skill.values())) if complete else None,
            "by_fold": rmse_skill,
        },
        "gate": {
            "name": "the candidate's Poisson deviance below persistence's in every fold",
            "passed": all(below.values()) if complete else None,
            "by_fold": below,
        },
        "paired": None if against_name is None else _paired(scored, complete),
        "work": {
            "folds": len(results),
            "folds_scored": len(scored),
            "rows_fitted": {str(r.fold.scored_year): r.rows_fitted for r in scored},
            "rows_scored": {str(r.fold.scored_year): r.rows_scored for r in scored},
        },
        "errors": len(failed),
    }


def _paired(scored: Sequence[FoldScore], complete: bool) -> dict[str, Any]:
    """The candidate against the other method: the difference in RMSE skill against persistence
    per fold and in the metric, each with the standard deviation of that difference over the
    resamples."""
    by_fold: dict[str, dict[str, float | None]] = {}
    for result in scored:
        assert result.paired is not None, "a fold scored without the method compared with"
        ours, theirs = result.skill["persistence"]["rmse"], result.paired.against_rmse_skill
        by_fold[str(result.fold.scored_year)] = {
            "candidate": ours,
            "against": theirs,
            "difference": None if ours is None or theirs is None else ours - theirs,
            "paired_sd": _sd(result.paired.resampled_difference),
        }
    differences = [fold["difference"] for fold in by_fold.values()]
    resampled_metric = np.mean([r.paired.resampled_difference for r in scored], axis=0)
    return {
        "name": "the candidate's metric minus the other method's, on the same rows",
        "resamples": RESAMPLES,
        "seed": RESAMPLE_SEED,
        "metric_against": _mean([fold["against"] for fold in by_fold.values()])
        if complete
        else None,
        "difference": _mean(differences) if complete else None,
        "paired_sd": _sd(resampled_metric) if complete else None,
        "folds_higher": sum(1 for value in differences if value is not None and value > 0),
        "by_fold": by_fold,
    }


def _sd(resampled: npt.NDArray[np.float64]) -> float | None:
    """The standard deviation over the resamples, or None when a resample has no skill."""
    if np.isnan(resampled).any():
        return None
    return float(np.std(resampled, ddof=1))


def _fold_json(result: FoldScore | FoldFailure) -> dict[str, Any]:
    fold = {
        "scored_year": result.fold.scored_year,
        "fitting_years": list(result.fold.fitting_years),
    }
    if isinstance(result, FoldFailure):
        return fold | {"error": result.error}
    return fold | {
        "rows_fitted": result.rows_fitted,
        "rows_scored": result.rows_scored,
        "scores": result.scores,
        "skill": result.skill,
        "chosen": result.chosen,
        "absolute_error_reading": result.absolute_error_reading,
        "error": None,
    }


def _mean_over_folds(scored: Sequence[FoldScore]) -> dict[str, Any]:
    """Each score and skill averaged over the folds, each fold counted once."""
    first = scored[0]
    readings = [r.absolute_error_reading for r in scored]
    return {
        "rows_scored": sum(r.rows_scored for r in scored),
        "scores": {
            name: {score: _mean([r.scores[name][score] for r in scored]) for score in values}
            for name, values in first.scores.items()
        },
        "skill": {
            baseline: {score: _mean([r.skill[baseline][score] for r in scored]) for score in values}
            for baseline, values in first.skill.items()
        },
        "absolute_error_reading": None
        if any(reading is None for reading in readings)
        else {score: _mean([reading["scores"][score] for reading in readings]) for score in SCORES},
    }


def _mean(values: Sequence[float | None]) -> float | None:
    """The mean, or None when a value is missing: a skill against a perfect baseline."""
    if any(value is None for value in values):
        return None
    return float(np.mean(values))


def _digest(table: pd.DataFrame) -> str:
    """A fingerprint of the rows read, so logged attempts can show they read the same table."""
    hashed = pd.util.hash_pandas_object(table, index=False).to_numpy()
    return hashlib.sha256(hashed.tobytes()).hexdigest()[:16]


def harness_digest(files: Sequence[Path] = HARNESS_FILES) -> str:
    """A fingerprint of the harness code, so logged attempts can show they ran the same
    harness."""
    hashed = hashlib.sha256()
    for path in files:
        hashed.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return hashed.hexdigest()[:16]


def _span(years: Sequence[int]) -> str:
    years = sorted(years)
    if years == list(range(years[0], years[-1] + 1)) and len(years) > 1:
        return f"{years[0]} to {years[-1]}"
    return ", ".join(str(year) for year in years)


def render(run: dict[str, Any]) -> str:
    """The run as text: per fold and over the folds, then the metric, gate, work and errors."""
    names = _names(run)
    lines = [
        f"Candidate {run['candidate']}, scored against {', '.join(run['baselines'])}"
        + ("" if run["against"] is None else f", compared with {run['against']}"),
        f"Table {run['table']}: {_span(run['years_read'])}, {run['table_rows']:,} rows, "
        f"digest {run['table_digest']}",
        f"Harness digest {run['harness_digest']}",
    ]
    for fold in run["folds"]:
        title = f"Fold {fold['scored_year']}, fitted on {_span(fold['fitting_years'])}"
        lines.append("")
        if fold["error"]:
            lines.append(f"{title}: FAILED, {fold['error']}")
            continue
        lines.append(
            f"{title}: {fold['rows_fitted']:,} rows fitted on, {fold['rows_scored']:,} rows scored"
        )
        lines += _score_lines(names, run["baselines"], fold["scores"], fold["skill"])
        lines += _reading_lines(names, fold["absolute_error_reading"])
        lines += [
            f"  {names[name]} chose "
            + ", ".join(f"{setting} {value}" for setting, value in settings.items())
            for name, settings in fold["chosen"].items()
        ]
    mean = run["mean_over_folds"]
    if mean:
        lines += ["", f"Mean over the {len(run['folds'])} folds, each fold counted once"]
        lines += _score_lines(names, run["baselines"], mean["scores"], mean["skill"])
        if mean["absolute_error_reading"] is not None:
            reading = mean["absolute_error_reading"]
            lines.append(
                f"  {names[CANDIDATE]} with values below each fold's threshold shown as 0 "
                "(absolute-error reading, not in the metric): "
                + ", ".join(f"{score} {_number(reading[score])}" for score in SCORES)
            )
    metric, gate, work = run["metric"], run["gate"], run["work"]
    by_fold = ", ".join(f"{year} {_number(value)}" for year, value in metric["by_fold"].items())
    lines += [
        "",
        f"Metric, {metric['name']}: {_number(metric['value'])} ({by_fold})",
        f"Gate, {gate['name']}: "
        + {True: "passed", False: "failed", None: "not decided"}[gate["passed"]]
        + " ("
        + ", ".join(f"{year} {'yes' if ok else 'no'}" for year, ok in gate["by_fold"].items())
        + ")",
        f"Work: {work['folds_scored']} of {work['folds']} folds scored; rows fitted on "
        + ", ".join(f"{year} {rows:,}" for year, rows in work["rows_fitted"].items())
        + "; rows scored "
        + ", ".join(f"{year} {rows:,}" for year, rows in work["rows_scored"].items()),
        f"Errors: {run['errors']}",
    ]
    if run["paired"] is not None:
        lines += _paired_lines(run["against"], run["metric"]["value"], run["paired"])
    return "\n".join(lines)


def _reading_lines(names: dict[str, str], reading: dict[str, Any] | None) -> list[str]:
    if reading is None:
        return []
    return [
        f"  {names[CANDIDATE]} with values below {_number(reading['zero_below'])} shown as 0 "
        "(absolute-error reading, not in the metric): "
        + ", ".join(f"{score} {_number(reading['scores'][score])}" for score in SCORES)
    ]


def _names(run: dict[str, Any]) -> dict[str, str]:
    """The printed name of each forecaster key of the run."""
    compared = {CANDIDATE: f"{run['candidate']} (candidate)"}
    if run["against"] is not None:
        compared[AGAINST] = f"{run['against']} (against)"
    return compared | {name: name for name in run["baselines"]}


def _paired_lines(against: str, metric: float | None, paired: dict[str, Any]) -> list[str]:
    lines = [
        "",
        f"Against {against}, on the same rows: metric {_number(metric)} for the candidate, "
        f"{_number(paired['metric_against'])} for {against}; difference "
        f"{_number(paired['difference'])}, paired sd {_number(paired['paired_sd'])} "
        f"({paired['resamples']:,} resamples of the scored weeks in each fold, seed "
        f"{paired['seed']})",
    ]
    for year, fold in paired["by_fold"].items():
        lines.append(
            f"  {year}: RMSE skill against persistence {_number(fold['candidate'])} for the "
            f"candidate, {_number(fold['against'])} for {against}; difference "
            f"{_number(fold['difference'])}, paired sd {_number(fold['paired_sd'])}"
        )
    lines.append(
        f"  The candidate's RMSE skill is higher in {paired['folds_higher']} of "
        f"{len(paired['by_fold'])} folds"
    )
    return lines


def _score_lines(
    names: dict[str, str],
    baselines: Sequence[str],
    scores: dict[str, dict[str, float]],
    skills: dict[str, dict[str, Any]],
) -> list[str]:
    width = max(len(name) for name in names.values()) + len("skill against ")
    lines = [f"  {'':<{width}}{'MAE':>10}{'RMSE':>10}{'deviance':>10}"]
    for key, name in names.items():
        lines.append(f"  {name:<{width}}" + "".join(_cell(scores[key][s]) for s in SCORES))
    for baseline in baselines:
        label = f"skill against {baseline}"
        lines.append(f"  {label:<{width}}" + "".join(_cell(skills[baseline][s]) for s in SCORES))
    return lines


def _cell(value: float | None) -> str:
    return f"{_number(value):>10}"


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--candidate", required=True, choices=sorted(CANDIDATES))
    parser.add_argument(
        "--against",
        choices=sorted(CANDIDATES),
        help="also score this method on the same rows, with the paired noise of the difference",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="default: ml/data/forecast")
    parser.add_argument("--json", type=Path, help="also write the run as JSON to this path")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = table_path(args.out, Variant.ALL_DETECTIONS)
    table = read_table(path, last_year=LAST_YEAR)
    against = None if args.against is None else CANDIDATES[args.against]
    results = score_folds(table, CANDIDATES[args.candidate], against=against)
    run = report(args.candidate, path, table, results, against_name=args.against)
    print(render(run))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(run, indent=2) + "\n")
    if run["errors"]:
        raise SystemExit(f"{run['errors']} of {len(results)} folds failed")


if __name__ == "__main__":
    main()
