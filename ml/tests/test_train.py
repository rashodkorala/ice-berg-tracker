import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from forecast_data import dense_table

from iceberg_forecast.features import cubes_by_year, feature_names, feature_rows
from iceberg_forecast.split import SPLIT
from iceberg_forecast.table import TABLE_SCHEMA
from iceberg_forecast.train import (
    RUNS,
    Settings,
    find_active_cells,
    fit_run,
    read_table,
    scores,
)

WEEKS = range(10, 16)
YEARS = range(2020, 2027)
SMALL_GRID = (Settings(0.1, 3, 20), Settings(0.1, 3, 40))
MAIN, _, AFTER_CHANGE = RUNS


def random_table(seed: int) -> pd.DataFrame:
    random = np.random.default_rng(seed)
    return dense_table(
        {year: WEEKS for year in YEARS},
        lambda *_: np.nan if random.random() < 0.3 else float(random.gamma(0.4, 3.0)),
    )


def changed_years(table: pd.DataFrame, years: list[int], seed: int) -> pd.DataFrame:
    """The table with every value of `years` redrawn."""
    random = np.random.default_rng(seed)
    changed = table.copy()
    years_rows = changed["iso_year"].isin(years)
    n = int(years_rows.sum())
    changed.loc[years_rows, "rate"] = random.gamma(2.0, 5.0, n)
    changed.loc[years_rows, "looks"] = random.uniform(0.5, 3.0, n)
    changed.loc[years_rows, "dots"] = random.integers(0, 50, n)
    changed.loc[years_rows, "icedist_median_km"] = random.uniform(0, 300, n)
    return changed


def fitted(table: pd.DataFrame, run=MAIN):
    return fit_run(table, run, find_active_cells(table), with_icedist=True, grid=SMALL_GRID)


def test_F7_changing_2026_changes_no_setting_no_model_and_no_training_climatology():
    table = random_table(1)
    changed = changed_years(table, [2026], seed=2)

    original, after = fitted(table), fitted(changed)

    assert after.chosen == original.chosen
    assert after.selection_mae == original.selection_mae
    probe = feature_rows(cubes_by_year(table), SPLIT.known_years, SPLIT.known_years)
    probe = probe[feature_names(with_icedist=True)]
    np.testing.assert_array_equal(after.model.predict(probe), original.model.predict(probe))
    training_rows = [
        feature_rows(cubes_by_year(t), SPLIT.known_years, SPLIT.known_years)
        for t in (table, changed)
    ]
    pd.testing.assert_frame_equal(*training_rows)
    # The scores do move: the change reached the scored year.
    assert not after.scored["label"].equals(original.scored["label"])


def test_F8_model_and_baselines_are_scored_on_the_same_2026_rows():
    table = random_table(5)

    scored = fitted(table).scored

    rate = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    expected = {
        (week, cell)
        for (year, week, cell), value in rate.items()
        if year == 2026
        and not np.isnan(value)
        and not np.isnan(rate.get((2026, week + 1, cell), np.nan))
    }
    assert set(zip(scored["iso_week"], scored["cell"], strict=True)) == expected
    assert scored[["model", "persistence", "climatology", "label"]].notna().all().all()
    assert (scored["persistence"] == scored["rate"]).all()


def test_climatology_baseline_is_the_cells_mean_around_the_label_week_in_2020_to_2025():
    table = random_table(6)

    scored = fitted(table).scored

    row = scored[(scored["climatology_rate"].notna())].iloc[0]
    weeks = [row["iso_week"], row["iso_week"] + 1, row["iso_week"] + 2]
    past = table[
        (table["cell"] == row["cell"])
        & table["iso_year"].between(2020, 2025)
        & table["iso_week"].isin(weeks)
    ]
    assert row["climatology"] == pytest.approx(past["rate"].mean())


def test_the_run_after_the_detector_change_uses_no_year_before_2024():
    table = random_table(7)
    changed = changed_years(table, [2020, 2021, 2022, 2023], seed=8)

    original, after = fitted(table, AFTER_CHANGE), fitted(changed, AFTER_CHANGE)

    assert after.chosen == original.chosen
    assert after.selection_mae == original.selection_mae
    pd.testing.assert_frame_equal(
        after.scored.drop(columns="active"), original.scored.drop(columns="active")
    )


def test_scores_are_mae_rmse_and_skill_against_each_baseline():
    scored = pd.DataFrame(
        {
            "label": [0.0, 2.0, 4.0],
            "model": [1.0, 2.0, 4.0],
            "persistence": [0.0, 0.0, 0.0],
            "climatology": [2.0, 2.0, 2.0],
        }
    )

    result = scores(scored)

    assert result["rows"] == 3
    assert result["model"] == {
        "mae": pytest.approx(1 / 3, abs=1e-4),
        "rmse": pytest.approx(0.5774, abs=1e-4),
    }
    assert result["persistence"]["mae"] == 2.0
    assert result["climatology"]["mae"] == pytest.approx(4 / 3, abs=1e-4)
    assert result["skill_vs_persistence"] == pytest.approx(1 - (1 / 3) / 2, abs=1e-4)
    assert result["skill_vs_climatology"] == pytest.approx(1 - (1 / 3) / (4 / 3), abs=1e-3)


def test_F6_a_row_exists_only_when_next_weeks_rate_is_known():
    table = random_table(9)

    result = fitted(table)

    rate = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    with_label = [
        key
        for key in rate.index
        if key[0] in SPLIT.known_years
        and not np.isnan(rate.get((key[0], key[1] + 1, key[2]), np.nan))
    ]
    assert result.refit_rows == len(with_label)


def test_a_table_with_cells_of_the_cut_corner_is_refused(tmp_path):
    table = dense_table({2025: [10]}, lambda *_: 1.0)
    corner = table.iloc[[0]].assign(cell="57.0N 55.0W", cell_lat=57.0, cell_lon=-55.0)
    path = tmp_path / "cell_weeks_all_detections.parquet"
    pq.write_table(
        pa.Table.from_pandas(pd.concat([table, corner]), schema=TABLE_SCHEMA, preserve_index=False),
        path,
    )

    with pytest.raises(SystemExit) as error:
        read_table(path)

    assert "1 rows of cells outside the forecast region" in str(error.value)
