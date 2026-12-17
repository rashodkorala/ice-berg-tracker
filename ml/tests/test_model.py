"""The gradient boosting model the round's model candidates fit."""

import pandas as pd
import pytest

from iceberg_forecast.model import Settings, fit


def test_the_model_weights_each_row_by_the_looks_of_its_label_week():
    # Rows that look alike: half saw 1 berg per look over one look next week, half saw 3 per
    # look over three looks.
    rows = pd.DataFrame({"x": 0.0, "label": [1.0, 3.0] * 50, "label_looks": [1.0, 3.0] * 50})

    model = fit(rows, ["x"], Settings(0.1, 3, 20))

    # Weighted by looks, (1 * 1 + 3 * 3) / (1 + 3) = 2.5; unweighted it would be 2.0.
    assert model.predict(rows.iloc[:1])[0] == pytest.approx(2.5)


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
    pd.testing.assert_series_equal(
        pd.Series(model.predict(rows.iloc[:3])), pd.Series([1.0, 4.0, 4.0]), rtol=0.05
    )
    assert model.chosen() == {
        "learning_rate": 0.1,
        "max_depth": 1,
        "max_iter": 300,
    }
