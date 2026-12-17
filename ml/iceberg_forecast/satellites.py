"""Measure each satellite's dots against Sentinel-1C's and score 2026 again with them rescaled.

    uv run python -m iceberg_forecast.satellites [--data <folder>] [--json <path>]

The sensitivity run of section Satellites of docs/plans/2026-12-16-density-forecast.md. It uses
2026 information and was made after 2026 was scored, so it is not a score of the forecast, and it
changes nothing that train or predict do.

PAIRING_RULE below says how a satellite's ratio to Sentinel-1C is measured, and the output
records it. From 17 April 2026, Sentinel-1A and Sentinel-1D flew minutes apart, so one pass of
the table can hold frames of two satellites.

The 2026 rates are then rebuilt with each satellite's dots divided by its 2026 ratio, in both this
week's rate and the label. Shrunk persistence, persistence, climatology and zero are fitted as
train fits them, on the unscaled 2020 to 2025, and scored on the rows train scores. The rerun on
the unscaled table must reproduce the main run of metrics.json, or the command stops.

Writes `ml/results/forecast/satellite_sensitivity.json`.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from iceberg_forecast.baselines import chosen
from iceberg_forecast.cleaning import ICE_EDGE_KM
from iceberg_forecast.coverage import pass_looks
from iceberg_forecast.fetch import DEFAULT_OUT
from iceberg_forecast.region import Week, cell_col, cell_row, week_keys
from iceberg_forecast.scoring import SCORES
from iceberg_forecast.sources import FIXED_TARGETS_PATH, SourceError
from iceberg_forecast.table import (
    TableInputs,
    Variant,
    rate_of,
    read_inputs,
    read_table,
    table_path,
)
from iceberg_forecast.train import (
    DEFAULT_METRICS,
    DEFAULT_SCORE_YEAR,
    FORECASTS,
    MAIN,
    MODEL,
    PROCEDURE_NAME,
    find_active_cells,
    fit_run,
    scores,
)

logger = logging.getLogger(__name__)

REFERENCE = "Sentinel-1C"
# The satellite of the frames of a pass none of whose detections names a satellite.
NO_SATELLITE = "none"
# A satellite pass imaged a cell in full when it imaged this share of it. Simplifying the frame
# outlines moves a look by under 0.0015.
FULL_LOOK = 0.99
MIN_REFERENCE_PAIRS = 30
RESAMPLES = 2000
RESAMPLE_SEED = 0
# Where a satellite's extra dots are: length classes under 75 m, 75 to 150 m, 150 m and over.
LENGTH_EDGES_M = (75.0, 150.0)
CELL_WEEK = ["iso_year", "iso_week", "row", "col"]
DEFAULT_JSON = DEFAULT_METRICS.with_name("satellite_sensitivity.json")
PAIRING_RULE = (
    "A satellite pass is the frames of one pass that one satellite imaged. A frame's satellite "
    "is the one its detections name; a frame without detections takes the satellite of the "
    "nearest frame of its pass that has detections, and a pass without any detection has no "
    "satellite. A counted detection belongs to its frame's satellite pass. A pair is a "
    f"cell-week in which the satellite and {REFERENCE} each imaged the cell in full, at least "
    f"{FULL_LOOK} of it in one satellite pass; both passes lie in the same ISO week, so less "
    "than 7 days apart. Each side of a pair is that satellite's dots divided by its looks over "
    "all its full passes of the cell that week, so a satellite with several full passes counts "
    "their mean. The ratio is the sum of the satellite's side over the pairs divided by the sum "
    f"of {REFERENCE}'s. A ratio needs {MIN_REFERENCE_PAIRS} pairs in which {REFERENCE} counted "
    f"a dot; a satellite with fewer is left unscaled. The 95% interval is from {RESAMPLES:,} "
    "resamples of the pairs with replacement."
)
NOTE = (
    "This run uses 2026 information. It was made after 2026 was scored, it is not a score of "
    "the forecast, and nothing in it changes what train or predict do. It shows whether the "
    "satellite mix changes which forecaster scores best on 2026."
)


class SatelliteError(ValueError):
    """The satellites cannot be told apart, or the table is not the one the detections give."""


@dataclass(frozen=True)
class SatellitePasses:
    """The table's passes split by satellite."""

    # One row per satellite pass and cell it imaged: `satellite_pass` (the time of its first
    # frame), `satellite`, `shared` (its pass holds another satellite's frames too), the
    # `iso_year` and `iso_week` of its pass, `row`, `col` and `look`.
    looks: pd.DataFrame
    # The detections the all-detections table counts, with the `satellite` and `satellite_pass`
    # of their frame.
    dots: pd.DataFrame


def frame_satellites(frames: pd.DataFrame, detections: pd.DataFrame) -> pd.Series:
    """Each frame's satellite: the one its detections name, else the one of the nearest frame in
    time of its pass whose detections name one (the earlier on a tie), else NO_SATELLITE.

    A detection's `observed_at` is its frame's `frame_time`, so a frame's detections are those
    with its time, wherever they lie in the fetch box and whether or not a rule dropped them.
    """
    named = detections["sat"].dropna().groupby(detections["observed_at"])
    two = named.nunique()
    if (two > 1).any():
        raise SatelliteError(
            f"{int((two > 1).sum())} frames hold detections of two satellites, first at "
            f"{two.index[two > 1][0]}"
        )
    ordered = frames.assign(satellite=frames["frame_time"].map(named.first())).sort_values(
        "frame_time"
    )
    by_pass = ordered["pass_start"]
    known_at = ordered["frame_time"].where(ordered["satellite"].notna())
    before = ordered["satellite"].groupby(by_pass).ffill()
    after = ordered["satellite"].groupby(by_pass).bfill()
    after_is_nearer = known_at.groupby(by_pass).bfill() - ordered["frame_time"] < (
        ordered["frame_time"] - known_at.groupby(by_pass).ffill()
    )
    nearest = before.where(before.notna() & ~after_is_nearer, after)
    return nearest.fillna(NO_SATELLITE).reindex(frames.index)


def split_by_satellite(inputs: TableInputs) -> SatellitePasses:
    """The passes of the table's used weeks split by satellite, with each satellite pass's looks
    as the table's pass_looks measures them, and the counted detections of each."""
    frames = inputs.frames.assign(
        satellite=frame_satellites(inputs.frames, inputs.clean.detections)
    )
    frames["satellite_pass"] = frames.groupby(["pass_start", "satellite"])["frame_time"].transform(
        "min"
    )
    named = frames[frames["satellite"] != NO_SATELLITE]
    frames["shared"] = (
        frames["pass_start"].map(named.groupby("pass_start")["satellite"].nunique()) > 1
    )
    of_pass = frames.groupby("satellite_pass")[["pass_start", "satellite", "shared"]].first()
    looks = (
        pass_looks(frames.assign(pass_start=frames["satellite_pass"]))
        .rename(columns={"pass_start": "satellite_pass"})
        .join(of_pass, on="satellite_pass")
    )
    # A satellite pass lies in the week of its pass, as the table counts it.
    looks = pd.concat([looks, week_keys(looks.pop("pass_start"))], axis=1)

    # Every counted detection has a frame, or rule NO_FRAME would have dropped it.
    counted = inputs.counted(Variant.ALL_DETECTIONS)
    of_frame = frames.set_index("frame_time")[["satellite", "satellite_pass"]]
    dots = counted.drop(columns="sat").join(of_frame, on="observed_at")
    return SatellitePasses(looks=looks, dots=dots)


def check_split(table: pd.DataFrame, dots: pd.DataFrame) -> None:
    """Stop unless the dots split by satellite sum to the table's `dots` in every cell-week."""
    by_cell_week = dots.groupby(CELL_WEEK).size()
    split = by_cell_week.reindex(_cell_weeks(table), fill_value=0).to_numpy()
    differ = int((split != table["dots"].to_numpy()).sum())
    if differ or by_cell_week.sum() != table["dots"].sum():
        raise SatelliteError(
            f"the detections split by satellite differ from the table's dots in {differ} "
            "cell-weeks. Run python -m iceberg_forecast.table again"
        )


def _cell_weeks(table: pd.DataFrame) -> pd.MultiIndex:
    return pd.MultiIndex.from_arrays(
        [
            table["iso_year"].to_numpy(),
            table["iso_week"].to_numpy(),
            cell_row(table["cell_lat"].to_numpy()),
            cell_col(table["cell_lon"].to_numpy()),
        ],
        names=CELL_WEEK,
    )


def full_pass_rates(looks: pd.DataFrame, dots: pd.DataFrame) -> pd.DataFrame:
    """Per cell-week and satellite that imaged the cell in full that week, over its full
    satellite passes of the cell: `dots`, `looks`, `rate` (dots per look) and `first_pass`."""
    full = looks[looks["look"] >= FULL_LOOK]
    at = dots.groupby(["satellite_pass", "row", "col"]).size().rename("dots")
    full = full.join(at, on=["satellite_pass", "row", "col"]).fillna({"dots": 0})
    rates = full.groupby([*CELL_WEEK, "satellite"]).agg(
        dots=("dots", "sum"), looks=("look", "sum"), first_pass=("satellite_pass", "min")
    )
    rates["rate"] = rates["dots"] / rates["looks"]
    return rates.reset_index("satellite")


def pairs(rates: pd.DataFrame, satellite: str) -> pd.DataFrame:
    """The cell-weeks both `satellite` and REFERENCE imaged in full, with each side's columns,
    REFERENCE's suffixed `_reference`."""
    columns = ["dots", "rate", "first_pass"]
    return (
        rates.loc[rates["satellite"] == satellite, columns]
        .join(
            rates.loc[rates["satellite"] == REFERENCE, columns],
            how="inner",
            suffixes=("", "_reference"),
        )
        .sort_index()
    )


def _in_year(paired: pd.DataFrame, year: int) -> pd.DataFrame:
    return paired[paired.index.get_level_values("iso_year") == year]


def ratio(paired: pd.DataFrame) -> dict[str, Any]:
    """The satellite's dots per look over the pairs against REFERENCE's, with a 95% interval
    from RESAMPLES resamples of the pairs; null under MIN_REFERENCE_PAIRS."""
    with_reference_dots = int((paired["dots_reference"] > 0).sum())
    mine = paired["rate"].to_numpy(dtype=np.float64)
    theirs = paired["rate_reference"].to_numpy(dtype=np.float64)
    result: dict[str, Any] = {
        "pairs": len(paired),
        "pairs_with_reference_dots": with_reference_dots,
        "dots": int(paired["dots"].sum()),
        "dots_reference": int(paired["dots_reference"].sum()),
        "rate_sum": _number(mine.sum()),
        "rate_sum_reference": _number(theirs.sum()),
    }
    if with_reference_dots < MIN_REFERENCE_PAIRS:
        return result | {
            "ratio": None,
            "unscaled_because": f"{REFERENCE} counted a dot in {with_reference_dots} pairs, "
            f"fewer than {MIN_REFERENCE_PAIRS}",
        }
    draws = np.random.default_rng(RESAMPLE_SEED).integers(
        0, len(paired), size=(RESAMPLES, len(paired))
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        resampled = mine[draws].sum(axis=1) / theirs[draws].sum(axis=1)
    return result | {
        "ratio": _number(mine.sum() / theirs.sum()),
        "interval_95": [_number(value) for value in np.quantile(resampled, [0.025, 0.975])],
    }


def where_the_dots_are(
    split: SatellitePasses, rates: pd.DataFrame, satellite: str, year: int
) -> dict[str, Any]:
    """The ratio of `satellite` against REFERENCE in parts of the year's pairs: by month, by the
    detections' length and distance from the ice edge, and by whether the satellite's pass was
    shared with another satellite."""

    def ratio_of(looks: pd.DataFrame, dots: pd.DataFrame) -> dict[str, Any]:
        return ratio(_in_year(pairs(full_pass_rates(looks, dots), satellite), year))

    paired = _in_year(pairs(rates, satellite), year)
    weeks = paired.index.get_level_values("iso_week")
    months = [Week(year, int(week)).thursday.month for week in weeks]
    length = pd.cut(
        split.dots["length_m"],
        [0.0, *LENGTH_EDGES_M, np.inf],
        right=False,
        labels=["under 75 m", "75 to 150 m", "150 m and over"],
    )
    near_edge = split.dots["icedist_km"] <= ICE_EDGE_KM
    others = split.looks["satellite"] != satellite
    shared = split.looks["shared"]
    return {
        "by_month": {str(month): ratio(rows) for month, rows in paired.groupby(months, sort=True)},
        "by_length": {
            str(label): ratio_of(split.looks, split.dots[length == label])
            for label in length.cat.categories
        },
        "by_ice_edge": {
            f"{ICE_EDGE_KM:g} km or less": ratio_of(split.looks, split.dots[near_edge]),
            f"over {ICE_EDGE_KM:g} km": ratio_of(split.looks, split.dots[~near_edge]),
        },
        # Only the satellite's own passes are split; REFERENCE's are all kept.
        "by_pass": {
            "shared with another satellite": ratio_of(split.looks[others | shared], split.dots),
            "alone": ratio_of(split.looks[others | ~shared], split.dots),
        },
    }


def measure(split: SatellitePasses, table: pd.DataFrame) -> dict[str, Any]:
    """Per year of the table: each satellite's counted dots, looks and passes, and each
    satellite's ratio to REFERENCE with where its dots differ."""
    rates = full_pass_rates(split.looks, split.dots)
    years: dict[str, Any] = {}
    for year in sorted(int(year) for year in table["iso_year"].unique()):
        looks = split.looks[split.looks["iso_year"] == year]
        dots = split.dots[split.dots["iso_year"] == year]
        satellites = sorted(set(looks["satellite"]) | set(dots["satellite"]))
        measured = [name for name in satellites if name not in (REFERENCE, NO_SATELLITE)]
        ratios = {}
        for satellite in measured:
            paired = _in_year(pairs(rates, satellite), year)
            ratios[satellite] = ratio(paired)
            if ratios[satellite]["ratio"] is not None:
                gap = (paired["first_pass"] - paired["first_pass_reference"]).abs().median()
                ratios[satellite]["median_days_apart"] = _number(gap / pd.Timedelta(days=1))
                ratios[satellite] |= where_the_dots_are(split, rates, satellite, year)
        years[str(year)] = {
            "table_dots": int(table.loc[table["iso_year"] == year, "dots"].sum()),
            "table_looks": _number(table.loc[table["iso_year"] == year, "looks"].sum()),
            "satellites": {name: _totals(looks, dots, name) for name in satellites},
            "ratios": ratios,
        }
    return years


def _totals(looks: pd.DataFrame, dots: pd.DataFrame, satellite: str) -> dict[str, Any]:
    """A satellite's counted dots, looks and satellite passes in the rows given."""
    own = looks[looks["satellite"] == satellite]
    return {
        "dots": int((dots["satellite"] == satellite).sum()),
        "looks": _number(own["look"].sum()),
        "passes": int(own["satellite_pass"].nunique()),
        "shared_passes": int(own.loc[own["shared"], "satellite_pass"].nunique()),
    }


def rescaled(
    table: pd.DataFrame, dots: pd.DataFrame, ratios: Mapping[str, float], year: int
) -> pd.DataFrame:
    """The table with `year`'s rates rebuilt from each satellite's dots divided by its ratio. A
    satellite without a ratio, REFERENCE among them, is left unscaled."""
    of_year = dots[dots["iso_year"] == year]
    weight = 1.0 / of_year["satellite"].map(ratios).fillna(1.0)
    scaled_dots = weight.groupby([of_year[column] for column in CELL_WEEK]).sum()
    rows = table["iso_year"] == year
    out = table.copy()
    out.loc[rows, "rate"] = rate_of(
        pd.Series(
            scaled_dots.reindex(_cell_weeks(table[rows]), fill_value=0.0).to_numpy(),
            index=table.index[rows],
        ),
        table.loc[rows, "looks"],
    )
    return out


def rescore(table: pd.DataFrame, scaled: pd.DataFrame, score_year: int) -> dict[str, Any]:
    """Train's main run on `table` and on `scaled`, each fitted on the unscaled years before
    `score_year` and scored on its rows of `score_year`: all rows and active cells."""
    active = find_active_cells(table)
    unscaled_run = fit_run(table, MAIN, score_year, active)
    scaled_run = fit_run(scaled, MAIN, score_year, active)
    settings = chosen(unscaled_run.forecaster)
    if chosen(scaled_run.forecaster) != settings:
        raise SatelliteError(
            f"the fit on the rescaled table chose {chosen(scaled_run.forecaster)}, not "
            f"{settings}: rescaling {score_year} reached the fit"
        )
    return {
        "settings_chosen": settings,
        "unscaled": _scores(unscaled_run.scored),
        "rescaled": _scores(scaled_run.scored),
    }


def _scores(scored: pd.DataFrame) -> dict[str, Any]:
    return {"all_rows": scores(scored), "active_cells": scores(scored[scored["active"]])}


def run(data_dir: Path, fixed_targets: Path, metrics_path: Path) -> dict[str, Any]:
    table = read_table(table_path(data_dir, Variant.ALL_DETECTIONS))
    split = split_by_satellite(read_inputs(data_dir, fixed_targets))
    check_split(table, split.dots)
    years = measure(split, table)
    measured = years[str(DEFAULT_SCORE_YEAR)]["ratios"]
    ratios = {
        name: entry["ratio"] for name, entry in measured.items() if entry["ratio"] is not None
    }
    rescored = rescore(
        table, rescaled(table, split.dots, ratios, DEFAULT_SCORE_YEAR), DEFAULT_SCORE_YEAR
    )
    expected = _main_scores(metrics_path)
    if rescored["unscaled"] != expected:
        raise SatelliteError(
            f"the rerun of the main run on the unscaled table does not reproduce {metrics_path}: "
            f"{rescored['unscaled']} against {expected}. Run python -m iceberg_forecast.train "
            "again, or pass the metrics.json of the table read"
        )
    satellites = years[str(DEFAULT_SCORE_YEAR)]["satellites"]
    return {
        "note": NOTE,
        "spec": "docs/plans/2026-12-16-density-forecast.md, section Satellites",
        "pairing": {
            "reference": REFERENCE,
            "full_look": FULL_LOOK,
            "min_reference_pairs": MIN_REFERENCE_PAIRS,
            "resamples": RESAMPLES,
            "seed": RESAMPLE_SEED,
            "rule": PAIRING_RULE,
        },
        "years": years,
        "rescored": {
            "score_year": DEFAULT_SCORE_YEAR,
            # The forecast scored as `model`, as in metrics.json.
            "procedure": PROCEDURE_NAME,
            "divisors": {name: ratios.get(name, 1.0) for name in satellites},
        }
        | rescored,
    }


def _main_scores(metrics_path: Path) -> dict[str, Any]:
    try:
        return json.loads(metrics_path.read_text())["runs"][MAIN.name]["scores"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SatelliteError(
            f"Cannot read the main run's scores in {metrics_path}: {exc!r}"
        ) from exc


def _number(value: float) -> float | None:
    """Rounded for the report; None for an infinite or undefined value."""
    return round(float(value), 4) if np.isfinite(value) else None


def render(result: dict[str, Any]) -> str:
    lines = [result["note"], ""]
    for year, entry in result["years"].items():
        for name, measured in entry["ratios"].items():
            if measured["ratio"] is None:
                lines.append(f"{year} {name}: unscaled, {measured['unscaled_because']}")
                continue
            low, high = measured["interval_95"]
            lines.append(
                f"{year} {name}: {measured['ratio']} times {REFERENCE} (95% {low} to {high}) on "
                f"{measured['pairs']} pairs, {measured['dots']} against "
                f"{measured['dots_reference']} dots"
            )
    rescored = result["rescored"]
    lines += [
        "",
        f"{rescored['score_year']}, all rows: MAE, RMSE and deviance, unscaled then rescaled",
    ]
    unscaled, scaled = rescored["unscaled"]["all_rows"], rescored["rescaled"]["all_rows"]
    for forecast in FORECASTS:
        name = rescored["procedure"] if forecast == MODEL else forecast
        lines.append(
            f"  {name:<20}"
            + "".join(f"{unscaled[forecast][score]:>9.4f}" for score in SCORES)
            + "  |"
            + "".join(f"{scaled[forecast][score]:>9.4f}" for score in SCORES)
        )
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_OUT,
        help="the folder of extracted/ and table/; default: ml/data/forecast",
    )
    parser.add_argument(
        "--fixed-targets",
        type=Path,
        default=FIXED_TARGETS_PATH,
        help="default: apps/api/app/data/fixed_targets.json",
    )
    parser.add_argument(
        "--metrics",
        type=Path,
        default=DEFAULT_METRICS,
        help="the metrics.json the unscaled rerun must reproduce; "
        "default: ml/results/forecast/metrics.json",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=DEFAULT_JSON,
        help="where to write the result; default: ml/results/forecast/satellite_sensitivity.json",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        result = run(args.data, args.fixed_targets, args.metrics)
    except (SatelliteError, SourceError) as exc:
        raise SystemExit(f"satellites stopped: {exc}") from exc
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, indent=2) + "\n")
    print(render(result))
    logger.info("written to %s", args.json)


if __name__ == "__main__":
    main()
