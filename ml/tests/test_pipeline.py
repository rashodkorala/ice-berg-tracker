"""The four steps after the fetch, run on a made-up world written as extracted months.

In the world, bergs drift one cell south a week: next week's rate in a cell is this week's
rate in the cell to its north, and new bergs enter along the northern edge. Every week one
pass images the whole fetch box, and bergs lie in the parts of it left out of the region too.
"""

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
from forecast_data import write_extracted

from iceberg_forecast.fetch import Month
from iceberg_forecast.raw import DETECTIONS_SCHEMA
from iceberg_forecast.region import (
    CELL_HEIGHT_DEG,
    CELL_WIDTH_DEG,
    FETCH_BOX,
    GRID_COLS,
    GRID_ROWS,
    REGION_COLS,
    REGION_ROWS,
    Week,
    cell_name,
    cell_south,
    cell_west,
)

YEARS = range(2020, 2027)
MAX_BERGS = 3
ML_DIR = Path(__file__).resolve().parents[1]


def run_step(step: str, *args: str) -> None:
    """Run a step as its command does, `python -m iceberg_forecast.<step>`, from ml/."""
    subprocess.run(
        [sys.executable, "-m", f"iceberg_forecast.{step}", *args], cwd=ML_DIR, check=True
    )


def weeks_of(year: int) -> list[Week]:
    """The weeks the table will use: 1 February to 31 March, from the zip windows below."""
    week = Week.of(pd.Timestamp(f"{year}-02-01", tz="UTC").to_pydatetime())
    if week.start.month == 1:
        week = week.plus(1)
    weeks = []
    while week.end <= pd.Timestamp(f"{year}-03-31 09:00", tz="UTC"):
        weeks.append(week)
        week = week.plus(1)
    return weeks


def drifting_counts(random: np.random.Generator, weeks: int) -> np.ndarray:
    """Bergs per cell, (week, row); every column of a row holds the same count."""
    counts = np.zeros((weeks, GRID_ROWS), dtype=int)
    counts[0] = random.integers(0, MAX_BERGS + 1, GRID_ROWS)
    for week in range(1, weeks):
        counts[week, :-1] = counts[week - 1, 1:]
        counts[week, -1] = random.integers(0, MAX_BERGS + 1)
    return counts


def bergs(random: np.random.Generator, year: int, imaged: pd.Timestamp, row_counts) -> pd.DataFrame:
    """The detections of one pass, each berg of a cell in its own quarter of the cell, so no
    two lie within 200 m."""
    lats, lons = [], []
    for row, count in enumerate(row_counts):
        for col in range(GRID_COLS):
            for quarter in range(count):
                south = cell_south(row) + (quarter // 2) * CELL_HEIGHT_DEG / 2
                west = cell_west(col) + (quarter % 2) * CELL_WIDTH_DEG / 2
                lats.append(south + random.uniform(0.01, CELL_HEIGHT_DEG / 2 - 0.01))
                lons.append(west + random.uniform(0.01, CELL_WIDTH_DEG / 2 - 0.01))
    n = len(lats)
    return pd.DataFrame(
        {
            "observed_at": [imaged] * n,
            "lat": lats,
            "lon": lons,
            "length_m": 90.0,
            "area_m2": 5000.0,
            "sig_hh": 150.0,
            "sig_hv": 120.0,
            "ib_score": 200.0,
            "icedist_km": 50.0,
            "ais_km": None if year < 2024 else 40.0,
            "sat": "Sentinel-1A",
        }
    ).astype({"ais_km": "float64"})[DETECTIONS_SCHEMA.names]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("forecast")
    random = np.random.default_rng(2026)
    counts_by_year = {}
    for year in YEARS:
        weeks = weeks_of(year)
        counts = drifting_counts(random, len(weeks))
        counts_by_year[year] = (weeks, counts)
        by_month: dict[int, tuple[list, dict]] = {2: ([], {}), 3: ([], {})}
        for week, row_counts in zip(weeks, counts, strict=True):
            imaged = pd.Timestamp(week.start + timedelta(days=2, hours=12))
            detections, frames = by_month[imaged.month]
            detections.append(bergs(random, year, imaged, row_counts))
            frames[imaged.to_pydatetime()] = FETCH_BOX.polygon
        windows = {
            2: [(f"{year}01250900", f"{year}02280900")],
            3: [(f"{year}02280900", f"{year}03310900")],
        }
        for month, (detections, frames) in by_month.items():
            write_extracted(
                out,
                Month(year, month),
                pd.concat(detections, ignore_index=True),
                frames,
                windows[month],
            )
    targets = out / "fixed_targets.json"
    targets.write_text(
        json.dumps({"format_version": 1, "targets": [{"latitude": 10.0, "longitude": 10.0}]})
    )

    run_step("table", "--out", str(out), "--fixed-targets", str(targets))
    run_step("train", "--data", str(out), "--out", str(out))
    run_step("predict", "--data", str(out), "--out", str(out))
    return out, counts_by_year


def test_table_counts_every_berg_of_every_cell_of_the_region_and_week(world):
    out, counts_by_year = world

    cell_weeks = pq.read_table(out / "table" / "cell_weeks_all_detections.parquet").to_pandas()

    expected = []
    for year, (weeks, counts) in counts_by_year.items():
        for week, row_counts in zip(weeks, counts, strict=True):
            for row, col in zip(REGION_ROWS, REGION_COLS, strict=True):
                expected.append((cell_name(row, col), year, week.iso_week, float(row_counts[row])))
    expected = pd.DataFrame(expected, columns=["cell", "iso_year", "iso_week", "rate"])
    merged = expected.merge(
        cell_weeks, on=["cell", "iso_year", "iso_week"], suffixes=("", "_table")
    )
    assert len(merged) == len(expected) == len(cell_weeks)
    np.testing.assert_allclose(merged["looks"], 1.0)
    np.testing.assert_allclose(merged["rate_table"], merged["rate"])


def test_train_scores_shrunk_persistence_and_every_baseline_in_every_run(world):
    out, _ = world

    metrics = json.loads((out / "metrics.json").read_text())

    assert set(metrics["runs"]) == {"main", "no_ice_edge", "after_detector_change"}
    for run in metrics["runs"].values():
        assert run["procedure"] == "shrunk_persistence"
        assert 0 <= run["settings_chosen"]["weight"] <= 1
        all_rows = run["scores"]["all_rows"]
        assert all_rows["rows"] > 1000
        # The forecast is shrunk persistence, also scored as a baseline.
        assert all_rows["model"] == all_rows["shrunk_persistence"]
        for baseline in ("persistence", "climatology", "zero"):
            assert set(all_rows[f"skill_vs_{baseline}"]) == {"mae", "rmse", "poisson_deviance"}
        assert run["absolute_error_reading"]["all_rows"]["rows"] == all_rows["rows"]
    # Next week's count in a cell is this week's count in the cell to its north, drawn apart
    # from its own, so pulling this week's count toward the cell's mean misses by less.
    main = metrics["runs"]["main"]["scores"]["all_rows"]
    assert main["skill_vs_persistence"]["rmse"] > 0
    assert metrics["round"]["errors"] == 0
    assert metrics["round"]["metric"]["value"] is not None
    per_year = metrics["per_year"]["all_detections"]
    assert per_year["2023"]["era"] == "before_detector_change"
    assert per_year["2024"]["era"] == "after_detector_change"
    assert per_year["2021"]["null_ais_km_share"] == 1.0
    assert (out / "models" / "main.joblib").exists()


def test_predict_pulls_each_cells_rate_this_week_toward_its_climatology(world):
    out, counts_by_year = world
    weeks, counts = counts_by_year[2026]
    next_week = weeks[-1].plus(1)
    weight = joblib.load(out / "models" / "main.joblib")["model"].weight

    forecast = pd.read_csv(out / f"forecast_main_{next_week}.csv")

    assert list(forecast.columns) == [
        "cell",
        "latitude",
        "longitude",
        "forecast_rate",
        "this_week_rate",
        "forecast_status",
    ]
    assert len(forecast) == len(REGION_ROWS) == 592
    assert forecast["forecast_rate"].between(0, MAX_BERGS).all()
    assert (forecast["forecast_status"] == "forecast").all()
    by_cell = forecast.set_index("cell")
    last = counts[-1]
    # The climatology of week t: the cell's mean rate in weeks t to t + 2 of 2020 to 2025.
    window = {weeks[-1].iso_week + offset for offset in (0, 1, 2)}
    for row in range(GRID_ROWS):
        past = [
            year_counts[at][row]
            for year in range(2020, 2026)
            for at, week in enumerate(counts_by_year[year][0])
            if week.iso_week in window
            for year_counts in [counts_by_year[year][1]]
        ]
        cell = by_cell.loc[cell_name(row, 10)]
        assert cell["this_week_rate"] == last[row]
        expected = weight * last[row] + (1 - weight) * np.mean(past)
        assert cell["forecast_rate"] == pytest.approx(expected, abs=0.0005)
    assert by_cell.loc[cell_name(0, 10), "latitude"] == 43.25
