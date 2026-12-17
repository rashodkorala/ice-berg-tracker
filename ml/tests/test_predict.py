import joblib
import numpy as np
import pandas as pd
import pytest
from forecast_data import dense_table

from iceberg_forecast.features import cubes_by_year, feature_names, feature_rows
from iceberg_forecast.predict import forecast, load_fitted
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.train import Settings, fit

NEVER_IMAGED = (int(REGION_ROWS[0]), int(REGION_COLS[0]))


def table_and_run(seed: int) -> tuple[pd.DataFrame, dict]:
    """A table of 2025 and 2026 in which one cell is never imaged, and a run fitted on 2025."""
    random = np.random.default_rng(seed)
    table = dense_table(
        {2025: range(10, 16), 2026: range(10, 16)},
        lambda year, week, row, col: (
            np.nan if (row, col) == NEVER_IMAGED else float(random.gamma(0.4, 3.0))
        ),
    )
    rows = feature_rows(cubes_by_year(table), [2025], climatology_years=[2025])
    model = fit(rows[rows["label"].notna()], feature_names(True), Settings(0.1, 3, 20))
    run = {"model": model, "run": "main", "variant": "all_detections", "known_years": [2025]}
    return table, run


def test_predict_leaves_out_a_cell_no_week_of_the_table_imaged():
    table, run = table_and_run(1)

    week, cells = forecast(table, run)

    assert str(week) == "2026-W16"
    assert cell_name(*NEVER_IMAGED) not in set(cells["cell"])
    assert len(cells) == len(REGION_ROWS) - 1


def test_a_truncated_model_file_stops_predict_naming_it_and_the_train_step(tmp_path):
    _, run = table_and_run(2)
    path = tmp_path / "main.joblib"
    joblib.dump(run, path)
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

    with pytest.raises(SystemExit) as error:
        load_fitted(path)

    assert str(path) in str(error.value)
    assert "python -m iceberg_forecast.train" in str(error.value)


def test_a_model_file_of_another_shape_stops_predict(tmp_path):
    path = tmp_path / "main.joblib"
    joblib.dump({"model": "not a model"}, path)

    with pytest.raises(SystemExit) as error:
        load_fitted(path)

    assert str(path) in str(error.value)
