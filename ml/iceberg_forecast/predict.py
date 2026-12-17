"""Forecast each cell's rate for the week after the table's last week of the year a run was
trained to score.

    uv run python -m iceberg_forecast.predict [--run <name>] [--out <folder>]

Reads the run's forecaster from `<folder>/models/` (default `ml/data/forecast`, where train
writes it) and the table from `--data`, only up to the year the run scores: a run trained by
`train --score-year 2025 --out <folder>` forecasts the week after the last week of 2025.

Writes `<folder>/forecast_<run>_<year>-W<week>.csv`, one row per cell any week of the table
imaged, highest forecast first. Shrunk persistence starts from this week's rate, so a cell this
week did not image has no forecast.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from iceberg_forecast.features import cubes_by_year, feature_rows
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.folds import LABEL_COLUMNS
from iceberg_forecast.region import CELL_HEIGHT_DEG, CELL_WIDTH_DEG, Week
from iceberg_forecast.table import Variant, read_table, table_path
from iceberg_forecast.train import FORECASTER, RUNS, model_path

logger = logging.getLogger(__name__)


def forecast(table: pd.DataFrame, fitted: dict[str, Any]) -> tuple[Week, pd.DataFrame]:
    """The week after the table's last week, and each cell's forecast `rate` for it.

    `latitude` and `longitude` are the cell's centre. `this_week_rate` is null where the
    last week did not image the cell, and so is `forecast_rate`. Cells that no week of the table
    imaged are left out: there is nothing to forecast them from.
    """
    last_year = int(table["iso_year"].max())
    last = Week(last_year, int(table.loc[table["iso_year"] == last_year, "iso_week"].max()))
    rows = feature_rows(cubes_by_year(table), [last.iso_year], fitted["known_years"])
    rows = rows[rows["iso_week"] == last.iso_week]
    imaged = set(table.loc[table["rate"].notna(), "cell"])
    rows = rows[rows["cell"].isin(imaged)]
    result = pd.DataFrame(
        {
            "cell": rows["cell"],
            "latitude": rows["cell_lat"] + CELL_HEIGHT_DEG / 2,
            "longitude": rows["cell_lon"] + CELL_WIDTH_DEG / 2,
            "forecast_rate": fitted["model"]
            .predict(rows.drop(columns=list(LABEL_COLUMNS)))
            .round(3),
            "this_week_rate": rows["rate"].round(3),
        }
    )
    return last.plus(1), result.sort_values(
        ["forecast_rate", "cell"], ascending=[False, True], ignore_index=True, na_position="last"
    )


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
    week, cells = forecast(table, fitted)
    out_path = args.out / f"forecast_{args.run}_{week}.csv"
    cells.to_csv(out_path, index=False)
    logger.info("forecast for %s from run %s written to %s", week, args.run, out_path)
    print(f"Bergs per full look forecast for {week}, highest {min(10, len(cells))} cells:")
    print(cells.head(10).to_string(index=False))


if __name__ == "__main__":
    main()
