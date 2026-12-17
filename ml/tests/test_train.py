import json
import math

import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from forecast_data import RANDOM_WEEKS, RANDOM_YEARS, changed_years, dense_table, random_table

from iceberg_forecast import train as train_module
from iceberg_forecast.candidates import ShrunkPersistence
from iceberg_forecast.features import cubes_by_year, feature_rows
from iceberg_forecast.folds import FOLDS, harness_digest, score_fold
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.table import TABLE_SCHEMA, Variant, read_table, table_path
from iceberg_forecast.train import (
    RUNS,
    Destination,
    ForecasterFault,
    TableError,
    find_active_cells,
    fit_run,
    model_path,
    parse_args,
    run_metrics,
    scores,
    train,
)

MAIN, NO_ICE_EDGE, AFTER_CHANGE = RUNS
KNOWN_YEARS = (2020, 2021, 2022, 2023, 2024, 2025)
FORECASTS = ("model", "persistence", "climatology", "zero", "shrunk_persistence")


def fitted(table: pd.DataFrame, run=MAIN, score_year: int = 2026):
    return fit_run(table, run, score_year, find_active_cells(table))


def mean_deviance(label, forecast) -> float:
    """The mean Poisson deviance, each forecast floored at 0.01."""
    total = 0.0
    for y, mu in zip(label, forecast, strict=True):
        mu = max(mu, 0.01)
        total += 2 * ((y * math.log(y / mu) if y > 0 else 0.0) - y + mu)
    return total / len(label)


def test_F7_changing_2026_changes_nothing_the_run_fits_or_chooses_and_no_climatology():
    table = random_table(1)
    changed = changed_years(table, [2026], seed=2)

    original, after = fitted(table), fitted(changed)

    assert after.forecaster.weight == original.forecaster.weight
    assert after.forecaster.zero_below == original.forecaster.zero_below
    probe = feature_rows(cubes_by_year(table), KNOWN_YEARS, KNOWN_YEARS)
    np.testing.assert_array_equal(
        after.forecaster.predict(probe), original.forecaster.predict(probe)
    )
    # On the rows scored both times, the climatology baseline comes from 2020 to 2025 only.
    both = original.scored.merge(after.scored, on=["iso_week", "cell"], suffixes=("", "_after"))
    assert len(both) > 100
    np.testing.assert_array_equal(both["climatology_after"], both["climatology"])
    # The scores do move: the change reached the scored year.
    assert not after.scored["label"].equals(original.scored["label"])


def test_F8_the_forecast_and_every_baseline_are_scored_on_the_same_2026_rows():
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
    assert scored[[*FORECASTS, "label"]].notna().all().all()
    assert (scored["persistence"] == scored["rate"]).all()
    assert (scored["zero"] == 0.0).all()
    # The forecast is the round's result, shrunk persistence, which is also a baseline.
    assert (scored["model"] == scored["shrunk_persistence"]).all()


def test_the_forecast_is_this_weeks_rate_pulled_toward_the_climatology_by_its_weight():
    result = fitted(random_table(4))

    weight, scored = result.forecaster.weight, result.scored
    assert 0 < weight < 1
    np.testing.assert_allclose(
        scored["model"], weight * scored["rate"] + (1 - weight) * scored["climatology"], rtol=1e-12
    )


def test_climatology_baseline_is_the_cells_mean_around_the_label_week_in_2020_to_2025():
    table = random_table(6)

    scored = fitted(table).scored

    row = scored.iloc[0]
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
        {year: RANDOM_WEEKS for year in RANDOM_YEARS},
        lambda year, week, row, col: (
            np.nan
            if (year < 2026 and (row, col) == never) or random.random() < 0.3
            else float(random.gamma(0.4, 3.0))
        ),
    )

    result = fitted(table)

    rows = result.scored[result.scored["cell"] == cell_name(*never)]
    assert len(rows) > 0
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
        {year: [10] for year in RANDOM_YEARS},
        lambda year, week, row, col: float(dots_by_year.get((row, col), {}).get(year, 0)),
    )

    assert find_active_cells(table) == {cell_name(*twenty)}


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

    assert original.fold.fitting_years == (2024, 2025)
    assert after.forecaster.weight == original.forecaster.weight
    assert after.forecaster.zero_below == original.forecaster.zero_below
    pd.testing.assert_frame_equal(
        after.scored.drop(columns="active"), original.scored.drop(columns="active")
    )


def test_the_main_run_scoring_a_fold_year_agrees_with_the_harness_fold_of_that_year():
    table = random_table(15)
    fold = FOLDS[2]

    result = fitted(table, MAIN, fold.scored_year)
    harness = score_fold(table, fold, ShrunkPersistence())

    assert result.fold == fold
    assert result.rows_fitted == harness.rows_fitted
    assert len(result.scored) == harness.rows_scored
    measured = scores(result.scored)
    assert measured["model"] == {
        score: round(value, 4) for score, value in harness.scores["candidate"].items()
    }
    for baseline in ("persistence", "climatology", "zero", "shrunk_persistence"):
        assert measured[baseline] == {
            score: round(value, 4) for score, value in harness.scores[baseline].items()
        }


def test_scores_are_mae_rmse_and_deviance_with_skill_on_each_against_each_baseline():
    label = [0.0, 2.0, 4.0]
    forecasts = {
        "model": [1.0, 2.0, 4.0],
        "persistence": [0.0, 1.0, 5.0],
        "climatology": [2.0, 2.0, 2.0],
        "zero": [0.0, 0.0, 0.0],
        "shrunk_persistence": [0.5, 1.0, 4.5],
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
    for baseline in ("persistence", "climatology", "zero", "shrunk_persistence"):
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
                "shrunk_persistence": [0.5, 0.5],
            }
        )
    )

    assert result["skill_vs_persistence"]["mae"] is None
    assert result["skill_vs_zero"]["rmse"] is None
    assert result["skill_vs_climatology"]["mae"] == pytest.approx(1 - 0.25 / 1.0)


def test_F6_the_run_fits_on_the_rows_whose_next_weeks_rate_is_known():
    table = random_table(9)

    result = fitted(table)

    rate = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    with_label = [
        key
        for key in rate.index
        if key[0] in KNOWN_YEARS and not np.isnan(rate.get((key[0], key[1] + 1, key[2]), np.nan))
    ]
    assert result.rows_fitted == len(with_label)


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


def write_tables(data_dir, table: pd.DataFrame, with_summary: bool = True) -> None:
    """The table step's output: both variants' tables, here the same, and its summary."""
    for variant in Variant:
        path = table_path(data_dir, variant)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False), path)
    if with_summary:
        per_year = {str(year): {"weeks_used": 6} for year in RANDOM_YEARS}
        summary = {
            "variants": {variant.value: {"per_year": per_year} for variant in Variant},
            "windows": {str(year): {"start": f"{year}-03-01"} for year in RANDOM_YEARS},
        }
        (data_dir / "table" / "summary.json").write_text(json.dumps(summary))


def test_train_writes_each_runs_scores_settings_reading_and_the_rounds_folds(tmp_path):
    table = random_table(16)
    write_tables(tmp_path / "data", table)
    out = tmp_path / "out"

    metrics = train(tmp_path / "data", Destination.of(out), 2026)

    assert json.loads((out / "metrics.json").read_text()) == metrics
    assert set(metrics["runs"]) == {"main", "no_ice_edge", "after_detector_change"}
    assert metrics["runs_left_out"] == {}
    main = metrics["runs"]["main"]
    assert main["procedure"] == "shrunk_persistence"
    assert main["fitting_years"] == list(KNOWN_YEARS)
    saved = joblib.load(model_path(out, "main"))
    assert saved["score_year"] == 2026
    assert main["settings_chosen"] == {
        "weight": saved["model"].weight,
        "zero_below": saved["model"].zero_below,
    }
    all_rows = main["scores"]["all_rows"]
    assert set(all_rows) >= {*FORECASTS, "skill_vs_shrunk_persistence"}
    assert all_rows["skill_vs_shrunk_persistence"] == {
        "mae": 0.0,
        "rmse": 0.0,
        "poisson_deviance": 0.0,
    }
    # The absolute-error reading: the same forecast with every value below the threshold as 0.
    scored = fitted(table).scored
    shown = np.where(scored["model"] < saved["model"].zero_below, 0.0, scored["model"])
    reading = main["absolute_error_reading"]
    assert reading["zero_below"] == round(saved["model"].zero_below, 4)
    assert reading["all_rows"]["mae"] == round(float(np.mean(np.abs(shown - scored["label"]))), 4)
    # The round's folds, on the all-detections table up to 2025, with the harness's digest.
    round_ = metrics["round"]
    assert round_["candidate"] == "shrunk_persistence"
    assert round_["harness_digest"] == harness_digest()
    assert round_["years_read"] == list(KNOWN_YEARS)
    assert [fold["scored_year"] for fold in round_["folds"]] == [2023, 2024, 2025]
    assert round_["metric"]["value"] is not None
    assert "table" not in round_
    assert set(metrics["per_year"]["all_detections"]) == {str(year) for year in RANDOM_YEARS}


def test_train_reads_nothing_of_the_years_after_the_one_it_scores(tmp_path):
    table = random_table(17)
    changed = changed_years(table, [2026], 18)
    # A row the table check would refuse, which train must never read.
    cut = changed[changed["iso_year"] == 2026].iloc[[0]]
    changed = pd.concat([changed, cut.assign(cell="57.0N 55.0W", cell_lat=57.0, cell_lon=-55.0)])
    written = {}
    for name, version in (("original", table), ("changed", changed)):
        write_tables(tmp_path / name, version)
        out = tmp_path / name / "out"
        train(tmp_path / name, Destination.of(out), 2025)
        written[name] = (
            (out / "metrics.json").read_text(),
            {run: joblib.load(model_path(out, run))["model"] for run in ("main", "no_ice_edge")},
        )

    (metrics, models), (metrics_after, models_after) = written["original"], written["changed"]
    assert metrics_after == metrics
    probe = feature_rows(cubes_by_year(table), [2025], [2020, 2021, 2022, 2023, 2024])
    for run, model in models.items():
        np.testing.assert_array_equal(models_after[run].predict(probe), model.predict(probe))
    saved = json.loads(metrics)
    assert saved["score_year"] == 2025
    assert saved["runs"]["main"]["fitting_years"] == [2020, 2021, 2022, 2023, 2024]
    through_2025 = {str(year) for year in range(2020, 2026)}
    assert set(saved["per_year"]["all_detections"]) == through_2025
    assert set(saved["table"]["windows"]) == through_2025


def test_a_run_with_too_few_fitting_years_is_left_out_saying_why(tmp_path):
    write_tables(tmp_path, random_table(19))
    out = tmp_path / "out"

    metrics = train(tmp_path, Destination.of(out), 2025)

    assert set(metrics["runs"]) == {"main", "no_ice_edge"}
    reason = metrics["runs_left_out"]["after_detector_change"]
    assert "2024" in reason and "needs 2" in reason
    assert not model_path(out, "after_detector_change").exists()
    assert model_path(out, "main").exists()


def test_scoring_another_year_than_2026_needs_its_own_output_folder(tmp_path):
    with pytest.raises(SystemExit):
        parse_args(["--score-year", "2025"])

    args = parse_args(["--score-year", "2025", "--out", str(tmp_path)])

    assert (args.score_year, args.out) == (2025, tmp_path)
    assert Destination.of(tmp_path).metrics == tmp_path / "metrics.json"


def test_train_without_the_tables_summary_stops_naming_it_and_the_table_step(tmp_path):
    write_tables(tmp_path, random_table(10), with_summary=False)
    out = tmp_path / "out"

    with pytest.raises(SystemExit) as error:
        train(tmp_path, Destination.of(out), 2026)

    assert str(tmp_path / "table" / "summary.json") in str(error.value)
    assert "python -m iceberg_forecast.table" in str(error.value)
    assert not out.exists()


def test_a_year_a_run_needs_missing_from_the_table_stops_train_naming_file_and_year(tmp_path):
    table = random_table(11)
    write_tables(tmp_path, table[table["iso_year"] != 2021])
    out = tmp_path / "out"

    with pytest.raises(SystemExit) as error:
        train(tmp_path, Destination.of(out), 2026)

    message = str(error.value)
    assert str(table_path(tmp_path, Variant.ALL_DETECTIONS)) in message
    assert "no row of 2021" in message
    assert "python -m iceberg_forecast.fetch --years 2021 --months 2-8" in message
    assert not out.exists()


@pytest.mark.parametrize("years", [(2026,), KNOWN_YEARS], ids=["scored", "fitting"])
def test_years_with_no_rate_stop_the_run_naming_the_run_and_its_years(years):
    table = random_table(12)
    blank = table["iso_year"].isin(years)
    table.loc[blank, "rate"] = np.nan
    table.loc[blank, ["looks", "dots"]] = 0

    with pytest.raises(TableError) as error:
        fitted(table)

    message = str(error.value)
    assert "run main cannot fit on 2020, 2021, 2022, 2023, 2024, 2025 and score 2026" in message
    assert "python -m iceberg_forecast.table" in message


class NoForecast:
    """A procedure whose forecasts are all NaN."""

    def fit(self, history):
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return np.full(len(rows), np.nan)


def test_a_forecast_the_harness_cannot_score_is_the_forecasters_fault_not_the_tables(
    monkeypatch,
):
    monkeypatch.setattr(train_module, "PROCEDURE", NoForecast())

    with pytest.raises(ForecasterFault) as error:
        fitted(random_table(13))

    message = str(error.value)
    assert "run main" in message and "as NaN, infinite or below 0" in message
    assert "forecaster's code is at fault, not the table" in message
    assert "iceberg_forecast.table" not in message
