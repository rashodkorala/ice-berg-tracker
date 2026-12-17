import json
import math

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from forecast_data import dense_table

from iceberg_forecast.features import cubes_by_year, feature_names, feature_rows
from iceberg_forecast.model import Settings, fit
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.split import SPLIT
from iceberg_forecast.table import TABLE_SCHEMA, Variant, read_table, table_path
from iceberg_forecast.train import (
    RUNS,
    TableError,
    find_active_cells,
    fit_run,
    run_metrics,
    scores,
    train,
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


def fitted(table: pd.DataFrame, run=MAIN, grid=SMALL_GRID):
    return fit_run(table, run, find_active_cells(table), with_icedist=True, grid=grid)


def mean_deviance(label, forecast) -> float:
    """The mean Poisson deviance, each forecast floored at 0.01."""
    total = 0.0
    for y, mu in zip(label, forecast, strict=True):
        mu = max(mu, 0.01)
        total += 2 * ((y * math.log(y / mu) if y > 0 else 0.0) - y + mu)
    return total / len(label)


def test_F7_changing_2026_changes_no_setting_no_model_and_no_climatology():
    table = random_table(1)
    changed = changed_years(table, [2026], seed=2)

    original, after = fitted(table), fitted(changed)

    assert after.chosen == original.chosen
    assert after.selection_deviance == original.selection_deviance
    assert after.model.cap == original.model.cap
    probe = feature_rows(cubes_by_year(table), SPLIT.known_years, SPLIT.known_years)
    np.testing.assert_array_equal(after.model.predict(probe), original.model.predict(probe))
    # On the rows scored both times, the climatology baseline comes from 2020 to 2025 only.
    both = original.scored.merge(after.scored, on=["iso_week", "cell"], suffixes=("", "_after"))
    assert len(both) > 100
    np.testing.assert_array_equal(both["climatology_after"], both["climatology"])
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
    forecasts = ["model", "persistence", "climatology", "zero"]
    assert scored[[*forecasts, "label"]].notna().all().all()
    assert (scored["persistence"] == scored["rate"]).all()
    assert (scored["zero"] == 0.0).all()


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


def test_climatology_baseline_is_the_regions_mean_where_no_year_imaged_the_cell():
    random = np.random.default_rng(13)
    never = (int(REGION_ROWS[100]), int(REGION_COLS[100]))
    table = dense_table(
        {year: WEEKS for year in YEARS},
        lambda year, week, row, col: (
            np.nan
            if (year < 2026 and (row, col) == never) or random.random() < 0.3
            else float(random.gamma(0.4, 3.0))
        ),
    )

    result = fitted(table)

    rows = result.scored[result.scored["cell"] == cell_name(*never)]
    assert len(rows) > 0
    assert result.climatology_fallback_rows == len(rows)
    past = table[table["iso_year"].between(2020, 2025)]
    for _, row in rows.iterrows():
        weeks = [row["iso_week"], row["iso_week"] + 1, row["iso_week"] + 2]
        region_mean = past.loc[past["iso_week"].isin(weeks), "rate"].mean()
        assert row["climatology"] == pytest.approx(region_mean)


def test_active_cells_are_those_with_20_or_more_dots_in_2020_to_2024():
    twenty, nineteen, late = ((int(REGION_ROWS[i]), int(REGION_COLS[i])) for i in (10, 20, 30))
    dots_by_year = {
        # 4 a year from 2020 to 2024: 20.
        twenty: {2020: 4, 2021: 4, 2022: 4, 2023: 4, 2024: 4, 2025: 0, 2026: 0},
        nineteen: {2020: 4, 2021: 4, 2022: 4, 2023: 4, 2024: 3, 2025: 9, 2026: 9},
        # Bergs only after 2024.
        late: {2020: 0, 2021: 0, 2022: 0, 2023: 0, 2024: 0, 2025: 50, 2026: 50},
    }
    table = dense_table(
        {year: [10] for year in YEARS},
        lambda year, week, row, col: float(dots_by_year.get((row, col), {}).get(year, 0)),
    )

    assert find_active_cells(table) == {cell_name(*twenty)}


def test_the_model_weights_each_row_by_the_looks_of_its_label_week():
    # Rows that look alike: half saw 1 berg per look over one look next week, half saw 3 per
    # look over three looks.
    rows = pd.DataFrame({"x": 0.0, "label": [1.0, 3.0] * 50, "label_looks": [1.0, 3.0] * 50})

    model = fit(rows, ["x"], Settings(0.1, 3, 20))

    # Weighted by looks, (1 * 1 + 3 * 3) / (1 + 3) = 2.5; unweighted it would be 2.0.
    assert model.predict(rows.iloc[:1])[0] == pytest.approx(2.5)


def test_a_scored_row_is_reported_under_the_month_of_its_label_week():
    result = fitted(random_table(14))

    by_month = run_metrics(result)["scores_by_month"]["all_rows"]

    # In 2026 the Thursdays of weeks 11 to 13 fall in March and those of weeks 14 and 15 in
    # April, so the rows of weeks 10 to 12 forecast March and those of 13 and 14 April.
    week = result.scored["iso_week"]
    assert set(by_month) == {"3", "4"}
    assert by_month["3"]["rows"] == int(week.between(10, 12).sum())
    assert by_month["4"]["rows"] == int(week.between(13, 14).sum())
    assert (week == 13).any()


def test_the_run_after_the_detector_change_uses_no_year_before_2024():
    table = random_table(7)
    changed = changed_years(table, [2020, 2021, 2022, 2023], seed=8)

    original, after = fitted(table, AFTER_CHANGE), fitted(changed, AFTER_CHANGE)

    assert after.chosen == original.chosen
    assert after.selection_deviance == original.selection_deviance
    pd.testing.assert_frame_equal(
        after.scored.drop(columns="active"), original.scored.drop(columns="active")
    )


def test_scores_are_mae_rmse_and_deviance_with_skill_on_each_against_each_baseline():
    label = [0.0, 2.0, 4.0]
    forecasts = {
        "model": [1.0, 2.0, 4.0],
        "persistence": [0.0, 1.0, 5.0],
        "climatology": [2.0, 2.0, 2.0],
        "zero": [0.0, 0.0, 0.0],
    }

    result = scores(pd.DataFrame({"label": label, **forecasts}))

    assert result["rows"] == 3
    expected = {
        name: {
            "mae": np.mean(np.abs(np.subtract(forecast, label))),
            "rmse": np.sqrt(np.mean(np.subtract(forecast, label) ** 2)),
            "poisson_deviance": mean_deviance(label, forecast),
        }
        for name, forecast in forecasts.items()
    }
    # The model misses only the first row, by 1: a deviance of 2 over 3 rows.
    assert expected["model"] == pytest.approx(
        {"mae": 1 / 3, "rmse": 3**-0.5, "poisson_deviance": 2 / 3}
    )
    for name, values in expected.items():
        assert result[name] == pytest.approx(values, abs=1e-4)
    for baseline in ("persistence", "climatology", "zero"):
        assert result[f"skill_vs_{baseline}"] == pytest.approx(
            {
                score: 1 - expected["model"][score] / expected[baseline][score]
                for score in ("mae", "rmse", "poisson_deviance")
            },
            abs=1e-4,
        )
    # The zero forecast's deviance is finite because it is floored at 0.01.
    assert math.isfinite(result["zero"]["poisson_deviance"])


def test_a_perfect_baseline_gives_no_skill_rather_than_a_division_by_zero():
    result = scores(
        pd.DataFrame(
            {
                "label": [0.0, 0.0],
                "model": [0.5, 0.0],
                "persistence": [0.0, 0.0],
                "climatology": [1.0, 1.0],
                "zero": [0.0, 0.0],
            }
        )
    )

    assert result["skill_vs_persistence"]["mae"] is None
    assert result["skill_vs_zero"]["rmse"] is None
    assert result["skill_vs_climatology"]["mae"] == pytest.approx(1 - 0.25 / 1.0)


def test_the_forecast_is_capped_at_the_largest_label_it_was_fitted_on():
    # Each of a and b quadruples the bergs, and no row has both: the log link multiplies the
    # two and would forecast 16 for a row with both, past the largest label, 4.
    rows = pd.DataFrame(
        {
            "a": [0, 1, 0] * 50,
            "b": [0, 0, 1] * 50,
            "label": [1.0, 4.0, 4.0] * 50,
            "label_looks": 1.0,
        }
    )
    both = pd.DataFrame({"a": [1], "b": [1]})

    model = fit(rows, ["a", "b"], Settings(0.1, 1, 300))

    assert model.cap == 4.0
    assert model.regressor.predict(both)[0] > 8.0
    assert model.predict(both)[0] == 4.0
    np.testing.assert_allclose(model.predict(rows.iloc[:3]), [1.0, 4.0, 4.0], rtol=0.05)


def test_the_scored_model_is_capped_at_the_largest_label_of_2020_to_2025():
    table = random_table(3)

    result = fitted(table)

    # Labels are the rates of weeks 11 to 15, the weeks with a week before them in the table.
    known = table[table["iso_year"].isin(SPLIT.known_years) & (table["iso_week"] > WEEKS[0])]
    assert result.model.cap == known["rate"].max()
    assert (result.scored["model"] <= result.model.cap).all()


def test_settings_are_picked_by_poisson_deviance_on_2025_not_by_absolute_error():
    table = random_table(2)
    # On this table the three settings rank one way by deviance and another by absolute error.
    grid = (Settings(0.1, 3, 5), Settings(0.1, 3, 20), Settings(0.1, 3, 80))

    result = fitted(table, grid=grid)

    cubes = cubes_by_year(table)
    picking = feature_rows(cubes, SPLIT.known_years, climatology_years=SPLIT.train_years)
    train = picking[picking["iso_year"].isin(SPLIT.train_years) & picking["label"].notna()]
    select = picking[
        (picking["iso_year"] == 2025) & picking["label"].notna() & picking["rate"].notna()
    ]
    deviance, absolute_error = {}, {}
    for settings in grid:
        forecast = fit(train, feature_names(with_icedist=True), settings).predict(select)
        deviance[settings] = mean_deviance(select["label"], forecast)
        absolute_error[settings] = np.mean(np.abs(forecast - select["label"]))
    assert result.selection_deviance == pytest.approx(deviance)
    assert result.chosen == min(grid, key=deviance.get)
    assert result.chosen != min(grid, key=absolute_error.get)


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


def write_cell_weeks(path, table: pd.DataFrame) -> None:
    pq.write_table(pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False), path)


def test_a_table_of_the_region_is_read_with_the_cells_across_each_cut_parts_edges(tmp_path):
    path = tmp_path / "cell_weeks_all_detections.parquet"
    write_cell_weeks(path, dense_table({2025: [10]}, lambda *_: 1.0))

    cells = set(read_table(path)["cell"])

    assert {"56.5N 55.0W", "57.0N 56.0W", "50.0N 61.0W", "49.5N 60.0W"} <= cells


@pytest.mark.parametrize(
    ("cell", "cell_lat", "cell_lon"),
    [("57.0N 55.0W", 57.0, -55.0), ("49.5N 61.0W", 49.5, -61.0)],
)
def test_a_table_with_a_cell_of_a_cut_part_is_refused(tmp_path, cell, cell_lat, cell_lon):
    table = dense_table({2025: [10]}, lambda *_: 1.0)
    cut = table.iloc[[0]].assign(cell=cell, cell_lat=cell_lat, cell_lon=cell_lon)
    path = tmp_path / "cell_weeks_all_detections.parquet"
    write_cell_weeks(path, pd.concat([table, cut]))

    with pytest.raises(SystemExit) as error:
        read_table(path)

    assert "1 rows of cells outside the forecast region" in str(error.value)


def write_tables(out_dir, table: pd.DataFrame, with_summary: bool = True) -> None:
    """The table step's output: both variants' tables, here the same, and its summary."""
    for variant in Variant:
        path = table_path(out_dir, variant)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False), path)
    if with_summary:
        summary = {"variants": {variant.value: {"per_year": {}} for variant in Variant}}
        (out_dir / "table" / "summary.json").write_text(json.dumps(summary))


def test_train_without_the_tables_summary_stops_naming_it_and_the_table_step(tmp_path):
    write_tables(tmp_path, random_table(10), with_summary=False)
    metrics = tmp_path / "metrics.json"

    with pytest.raises(SystemExit) as error:
        train(tmp_path, metrics)

    assert str(tmp_path / "table" / "summary.json") in str(error.value)
    assert "python -m iceberg_forecast.table" in str(error.value)
    assert not metrics.exists()


def test_a_year_the_split_needs_missing_from_the_table_stops_train_naming_file_and_year(
    tmp_path,
):
    table = random_table(11)
    write_tables(tmp_path, table[table["iso_year"] != 2021])
    metrics = tmp_path / "metrics.json"

    with pytest.raises(SystemExit) as error:
        train(tmp_path, metrics)

    message = str(error.value)
    assert str(table_path(tmp_path, Variant.ALL_DETECTIONS)) in message
    assert "no row of 2021" in message
    assert "python -m iceberg_forecast.fetch --years 2021 --months 2-8" in message
    assert not metrics.exists()
    assert not (tmp_path / "models").exists()


@pytest.mark.parametrize(
    ("years", "stage"),
    [((2026,), "score"), ((2025,), "pick settings on"), (tuple(range(2020, 2025)), "train on")],
)
def test_a_stage_whose_years_have_no_rate_stops_the_run_naming_the_years(years, stage):
    table = random_table(12)
    blank = table["iso_year"].isin(years)
    table.loc[blank, "rate"] = np.nan
    table.loc[blank, ["looks", "dots"]] = 0

    with pytest.raises(TableError) as error:
        fitted(table)

    assert f"no row to {stage}" in str(error.value)
    assert f"no cell-week of {', '.join(map(str, years))} has" in str(error.value)
