"""Forecast each cell's rate for the week after the table's last week of the year a run scores.

    uv run python -m iceberg_forecast.predict [--run <name>] [--out <folder>]

Reads the run's forecaster from `<folder>/models/` (default `ml/data/forecast`, where train
writes it) and the table from `--data`, only up to the year the run scores: a run trained by
`train --score-year 2025 --out <folder>` forecasts the week after the last week of 2025.

Writes `<folder>/forecast_<run>_<year>-W<week>.csv`, one row per cell any week of the table
imaged, highest forecast first. Shrunk persistence starts from this week's rate, so a cell the
table's last week did not image has no forecast: its `forecast_status` says so, and its
`forecast_rate` and `this_week_rate` read NA, never a blank that could pass for 0.

It pulls this week's rate toward the climatology of this week and the two after it in the
run's fitted years. When none of those years imaged any cell in those weeks there is nothing to
pull toward, and predict stops rather than fall back on another forecast.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from iceberg_forecast.features import (
    CLIMATOLOGY_WEEKS,
    YearRates,
    cubes_by_year,
    feature_rows,
    region_climatology,
)
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.folds import LABEL_COLUMNS
from iceberg_forecast.region import CELL_HEIGHT_DEG, CELL_WIDTH_DEG, Week
from iceberg_forecast.table import Variant, read_table, table_path
from iceberg_forecast.train import FORECASTER, RUNS, model_path

logger = logging.getLogger(__name__)

FORECAST = "forecast"
# How the CSV writes a missing rate.
MISSING = "NA"


@dataclass(frozen=True)
class Forecast:
    # The week after the table's last week.
    week: Week
    # One row per cell, as the CSV holds them.
    cells: pd.DataFrame
    # The fitted years the climatology of the table's last week draws on.
    climatology_years: list[int]
    fitted_years: list[int]


def forecast(table: pd.DataFrame, fitted: dict[str, Any]) -> Forecast:
    """The week after the table's last week, and each cell's forecast `rate` for it.

    `latitude` and `longitude` are the cell's centre. `this_week_rate` is null where the
    last week did not image the cell, and so is `forecast_rate`; `forecast_status` is FORECAST
    where there is a forecast and says why where there is none. Cells that no week of the table
    imaged are left out: there is nothing to forecast them from.
    """
    last_year = int(table["iso_year"].max())
    last = Week(last_year, int(table.loc[table["iso_year"] == last_year, "iso_week"].max()))
    fitted_rates = fitted["model"].climatology.rates
    drawn_on = climatology_years(last.iso_week, fitted_rates)
    if not drawn_on:
        raise SystemExit(no_climatology(fitted["run"], last, fitted_rates))
    rows = feature_rows(cubes_by_year(table), [last.iso_year], fitted["known_years"])
    rows = rows[rows["iso_week"] == last.iso_week]
    imaged = set(table.loc[table["rate"].notna(), "cell"])
    rows = rows[rows["cell"].isin(imaged)]
    forecast_rate = fitted["model"].predict(rows.drop(columns=list(LABEL_COLUMNS)))
    unexplained = np.isnan(forecast_rate) & rows["rate"].notna().to_numpy()
    if unexplained.any():
        raise SystemExit(
            f"The {type(fitted['model']).__name__} of run {fitted['run']} gave no forecast for "
            f"{int(unexplained.sum())} cells {last} imaged: a fault of the forecaster's code"
        )
    result = pd.DataFrame(
        {
            "cell": rows["cell"],
            "latitude": rows["cell_lat"] + CELL_HEIGHT_DEG / 2,
            "longitude": rows["cell_lon"] + CELL_WIDTH_DEG / 2,
            "forecast_rate": forecast_rate.round(3),
            "this_week_rate": rows["rate"].round(3),
            "forecast_status": np.where(
                np.isnan(forecast_rate), f"no forecast: not imaged in {last}", FORECAST
            ),
        }
    )
    return Forecast(
        week=last.plus(1),
        cells=result.sort_values(
            ["forecast_rate", "cell"],
            ascending=[False, True],
            ignore_index=True,
            na_position="last",
        ),
        climatology_years=drawn_on,
        fitted_years=[rates.year for rates in fitted_rates],
    )


def climatology_years(week: int, fitted_rates: Sequence[YearRates]) -> list[int]:
    """The fitted years the climatology of `week` draws on: those whose own region-wide
    climatology of that week exists, that is, those that imaged any cell in the weeks it
    covers. With none, even the region's climatology is NaN."""
    weeks = np.array([week])
    return [
        rates.year for rates in fitted_rates if not np.isnan(region_climatology(weeks, [rates])[0])
    ]


def no_climatology(run: str, last: Week, fitted_rates: Sequence[YearRates]) -> str:
    """Why `run` cannot forecast the week after `last`: none of its fitted years imaged the
    weeks the climatology of `last` covers."""
    covered = [last.iso_week + offset for offset in CLIMATOLOGY_WEEKS]
    seasons = {rates.year: _imaged_weeks(rates) for rates in fitted_rates}
    reach = ", ".join(
        f"{year} imaged weeks {weeks[0]} to {weeks[-1]}" if weeks else f"{year} imaged none"
        for year, weeks in seasons.items()
    )
    imaged = [week for weeks in seasons.values() for week in weeks]
    season = f", weeks {min(imaged)} to {max(imaged)}" if imaged else ""
    return (
        f"Run {run} cannot forecast {last.plus(1)}: it pulls {last}'s rate toward the rates of "
        f"weeks {covered[0]} to {covered[-1]} in its fitted years, and none of them imaged any "
        f"cell in those weeks ({reach}). A forecast for {last.plus(1)} needs a table whose last "
        f"week lies inside the fitted years' season{season}"
    )


def _imaged_weeks(rates: YearRates) -> list[int]:
    """The weeks in which the year imaged any cell."""
    imaged = ~np.isnan(rates.rate).all(axis=(1, 2))
    return [int(week) for week in rates.weeks[imaged]]


def load_fitted(path: Path) -> dict[str, Any]:
    """A run as `train` saved it, checked where it enters."""
    if not path.exists():
        raise SystemExit(
            f"{path} does not exist. Run python -m iceberg_forecast.train first; if it ran, "
            "runs_left_out in the metrics.json it wrote says why it left this run out"
        )
    try:
        fitted = joblib.load(path)
    # Unpickling a damaged file can raise nearly any exception, from pickle itself or from the
    # classes it rebuilds, so any failure of this one call is an unreadable model file.
    except Exception as exc:
        raise SystemExit(
            f"Cannot load {path}: {type(exc).__name__}: {exc}. "
            "Run python -m iceberg_forecast.train again"
        ) from exc
    if not (
        isinstance(fitted, dict)
        and isinstance(fitted.get("model"), FORECASTER)
        and fitted.get("variant") in [variant.value for variant in Variant]
        and isinstance(fitted.get("known_years"), list)
        and isinstance(fitted.get("score_year"), int)
    ):
        raise SystemExit(
            f"{path} is not a model file that train writes. "
            "Run python -m iceberg_forecast.train again"
        )
    return fitted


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
        default=DEFAULT_OUT,
        help="the folder train wrote models/ to, where the forecast is written; "
        "default: ml/data/forecast",
    )
    parser.add_argument(
        "--run",
        choices=[run.name for run in RUNS],
        default=RUNS[0].name,
        help=f"which trained run forecasts; default: {RUNS[0].name}",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    fitted = load_fitted(model_path(args.out, args.run))
    table = read_table(
        table_path(args.data, Variant(fitted["variant"])), last_year=fitted["score_year"]
    )
    result = forecast(table, fitted)
    week, cells = result.week, result.cells
    out_path = args.out / f"forecast_{args.run}_{week}.csv"
    cells.to_csv(out_path, index=False, na_rep=MISSING)
    without = int((cells["forecast_status"] != FORECAST).sum())
    drawn_on = climatology_summary(result)
    logger.info(
        "forecast for %s from run %s written to %s: %d of %d cells have a forecast, %d have "
        "none. %s",
        week,
        args.run,
        out_path,
        len(cells) - without,
        len(cells),
        without,
        drawn_on,
    )
    print(f"Bergs per full look forecast for {week}, highest {min(10, len(cells))} cells:")
    print(cells.head(10).to_string(index=False, na_rep=MISSING))
    if without:
        print(
            f"{without} of {len(cells)} cells have no forecast: {week.plus(-1)}, the table's last "
            "week, did not image them"
        )
    else:
        print(f"All {len(cells)} cells have a forecast")
    print(drawn_on)


def climatology_summary(result: Forecast) -> str:
    """How many fitted years the climatology draws on, so a thin one is visible."""
    years = ", ".join(str(year) for year in result.climatology_years)
    last = result.week.plus(-1).iso_week
    return (
        f"The climatology draws on {len(result.climatology_years)} of the "
        f"{len(result.fitted_years)} fitted years ({years}), those that imaged any cell in "
        f"weeks {last} to {last + CLIMATOLOGY_WEEKS[-1]}"
    )


if __name__ == "__main__":
    main()
