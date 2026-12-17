from dataclasses import replace

import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from forecast_data import changed_years, dense_table

from iceberg_forecast.predict import forecast, load_fitted, main
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.table import TABLE_SCHEMA, Variant, table_path
from iceberg_forecast.train import Run, fit_run, model_path

NEVER_IMAGED = (int(REGION_ROWS[0]), int(REGION_COLS[0]))
# Imaged in every week but the table's last.
NOT_LAST_WEEK = (int(REGION_ROWS[1]), int(REGION_COLS[1]))
YEARS = (2023, 2024, 2025, 2026)


def table_and_run(
    seed: int, score_year: int = 2026, weeks: dict[int, range] | None = None
) -> tuple[pd.DataFrame, dict]:
    """A table of 2023 to 2026, weeks 10 to 15 unless `weeks` says otherwise for a year, in
    which one cell is never imaged and another not in the last week, and a run fitted on the
    years from 2023 to the one before `score_year`, as train saves it."""
    random = np.random.default_rng(seed)
    weeks_by_year = {year: range(10, 16) for year in YEARS} | (weeks or {})
    table = dense_table(
        weeks_by_year,
        lambda year, week, row, col: (
            np.nan
            if (row, col) == NEVER_IMAGED
            or ((row, col) == NOT_LAST_WEEK and week == weeks_by_year[year][-1])
            else float(random.gamma(0.4, 3.0))
        ),
    )
    fitted = fit_run(table, Run("main", Variant.ALL_DETECTIONS, 2023), score_year, set())
    run = {
        "model": fitted.forecaster,
        "run": "main",
        "variant": "all_detections",
        "known_years": list(fitted.fold.fitting_years),
        "score_year": score_year,
    }
    return table, run


def write_table(data_dir, table: pd.DataFrame) -> None:
    path = table_path(data_dir, Variant.ALL_DETECTIONS)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False), path)


def write_run(directory, table: pd.DataFrame, run: dict) -> None:
    """The table and the run's model file where the predict command reads them."""
    model_path(directory, run["run"]).parent.mkdir(parents=True)
    joblib.dump(run, model_path(directory, run["run"]))
    write_table(directory, table)


def test_predict_leaves_out_a_cell_no_week_of_the_table_imaged():
    table, run = table_and_run(1)

    result = forecast(table, run)
    cells = result.cells

    assert str(result.week) == "2026-W16"
    assert cell_name(*NEVER_IMAGED) not in set(cells["cell"])
    assert len(cells) == len(REGION_ROWS) - 1


def test_predict_pulls_this_weeks_rate_toward_the_climatology_and_needs_this_weeks_rate():
    table, run = table_and_run(4)
    model = run["model"]

    cells = forecast(table, run).cells

    by_cell = cells.set_index("cell")
    rates = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    past = table[table["iso_year"].isin(run["known_years"]) & table["iso_week"].between(15, 17)]
    climatology = past.groupby("cell")["rate"].mean()
    for row, col in zip(REGION_ROWS[2:40], REGION_COLS[2:40], strict=True):
        cell = cell_name(row, col)
        expected = model.weight * rates[(2026, 15, cell)] + (1 - model.weight) * climatology[cell]
        assert by_cell.loc[cell, "forecast_rate"] == pytest.approx(expected, abs=0.0005)
    # A cell the last week did not image has neither this week's rate nor a forecast, says
    # why, and comes last.
    missing = by_cell.loc[cell_name(*NOT_LAST_WEEK)]
    assert np.isnan(missing["this_week_rate"]) and np.isnan(missing["forecast_rate"])
    assert missing["forecast_status"] == "no forecast: not imaged in 2026-W15"
    assert cells["cell"].iloc[-1] == cell_name(*NOT_LAST_WEEK)
    assert (cells["forecast_status"].iloc[:-1] == "forecast").all()


def test_a_cell_without_a_forecast_reads_NA_in_the_file_and_is_counted(tmp_path, capsys):
    table, run = table_and_run(8)
    model_path(tmp_path, "main").parent.mkdir(parents=True)
    joblib.dump(run, model_path(tmp_path, "main"))
    write_table(tmp_path, table)

    main(["--data", str(tmp_path), "--out", str(tmp_path)])

    lines = (tmp_path / "forecast_main_2026-W16.csv").read_text().splitlines()
    assert lines[0] == "cell,latitude,longitude,forecast_rate,this_week_rate,forecast_status"
    (missing,) = [line for line in lines if line.startswith(cell_name(*NOT_LAST_WEEK))]
    assert missing.split(",")[3:] == ["NA", "NA", "no forecast: not imaged in 2026-W15"]
    # No field is left blank, where a reader could take it for 0.
    assert not any(",," in line or line.endswith(",") for line in lines)
    cells = len(REGION_ROWS) - 1
    assert f"1 of {cells} cells have no forecast: 2026-W15" in capsys.readouterr().out


def test_a_forecast_missing_where_the_climatology_exists_stops_predict_as_a_fault(tmp_path):
    table, run = table_and_run(9)
    # A forecaster whose climatology covers the week but whose forecast is still NaN.
    write_run(tmp_path, table, run | {"model": replace(run["model"], weight=float("nan"))})

    with pytest.raises(SystemExit) as error:
        main(["--data", str(tmp_path), "--out", str(tmp_path)])

    assert f"no forecast for {len(REGION_ROWS) - 2} cells 2026-W15 imaged" in str(error.value)
    assert "a fault of the forecaster's code" in str(error.value)
    assert not list(tmp_path.glob("forecast_*.csv"))


def test_a_last_week_no_fitted_year_reaches_stops_predict_saying_so(tmp_path):
    # The fitted years 2023 to 2025 imaged weeks 10 to 15; 2026 runs on to week 16, so the
    # climatology of week 16 covers weeks 16 to 18, which none of them imaged. Every week train
    # scores, up to 15, still has one.
    table, run = table_and_run(10, weeks={2026: range(10, 17)})
    write_run(tmp_path, table, run)

    with pytest.raises(SystemExit) as error:
        main(["--data", str(tmp_path), "--out", str(tmp_path)])

    message = str(error.value)
    assert message.startswith("Run main cannot forecast 2026-W17")
    assert "weeks 16 to 18 in its fitted years, and none of them imaged any cell" in message
    for year in (2023, 2024, 2025):
        assert f"{year} imaged weeks 10 to 15" in message
    assert "needs a table whose last week lies inside the fitted years' season, weeks 10 to 15" in (
        message
    )
    assert "fault" not in message and "train" not in message
    assert not list(tmp_path.glob("forecast_*.csv"))


def test_predict_says_how_many_fitted_years_the_climatology_draws_on(tmp_path, capsys, caplog):
    # Only 2023 of the fitted years imaged week 18, the last week of 2026.
    table, run = table_and_run(11, weeks={2023: range(10, 19), 2026: range(10, 19)})
    write_run(tmp_path, table, run)

    with caplog.at_level("INFO", logger="iceberg_forecast.predict"):
        main(["--data", str(tmp_path), "--out", str(tmp_path)])

    said = (
        "The climatology draws on 1 of the 3 fitted years (2023), those that imaged any cell in "
        "weeks 18 to 20"
    )
    assert said in capsys.readouterr().out
    assert said in caplog.text
    assert (tmp_path / "forecast_main_2026-W19.csv").exists()


def test_predict_reads_the_table_only_up_to_the_year_the_run_scores(tmp_path):
    table, run = table_and_run(5, score_year=2025)
    model_path(tmp_path, "main").parent.mkdir(parents=True)
    joblib.dump(run, model_path(tmp_path, "main"))
    outputs = []
    for name, version in (("original", table), ("changed", changed_years(table, [2026], 6))):
        write_table(tmp_path / name, version)
        main(["--data", str(tmp_path / name), "--out", str(tmp_path)])
        written = tmp_path / "forecast_main_2025-W16.csv"
        outputs.append(written.read_text())
        written.unlink()

    assert outputs[0] == outputs[1]
    assert not list(tmp_path.glob("forecast_main_2026-*.csv"))


def test_a_run_train_left_out_stops_predict_saying_where_train_says_why(tmp_path):
    with pytest.raises(SystemExit) as error:
        load_fitted(model_path(tmp_path, "after_detector_change"))

    assert str(model_path(tmp_path, "after_detector_change")) in str(error.value)
    assert "runs_left_out" in str(error.value)


def test_a_truncated_model_file_stops_predict_naming_it_and_the_train_step(tmp_path):
    _, run = table_and_run(2)
    path = tmp_path / "main.joblib"
    joblib.dump(run, path)
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    with pytest.raises(SystemExit) as error:
        load_fitted(path)

    assert str(path) in str(error.value)
    assert "python -m iceberg_forecast.train" in str(error.value)


@pytest.mark.parametrize(
    "saved",
    [{"model": "not a model"}, "score_year"],
    ids=["not_a_model", "no_score_year"],
)
def test_a_model_file_of_another_shape_stops_predict(tmp_path, saved):
    if saved == "score_year":
        _, run = table_and_run(7)
        saved = {key: value for key, value in run.items() if key != "score_year"}
    path = tmp_path / "main.joblib"
    joblib.dump(saved, path)

    with pytest.raises(SystemExit) as error:
        load_fitted(path)

    assert str(path) in str(error.value)


def test_predict_refuses_a_table_with_a_cell_of_the_gulf_part_left_out(tmp_path):
    table, run = table_and_run(3)
    model_path(tmp_path, "main").parent.mkdir(parents=True)
    joblib.dump(run, model_path(tmp_path, "main"))
    gulf = table.iloc[[0]].assign(cell="49.5N 61.0W", cell_lat=49.5, cell_lon=-61.0)
    write_table(tmp_path, pd.concat([table, gulf]))

    with pytest.raises(SystemExit) as error:
        main(["--data", str(tmp_path), "--out", str(tmp_path)])

    assert "1 rows of cells outside the forecast region" in str(error.value)
    assert not list(tmp_path.glob("forecast_*.csv"))
