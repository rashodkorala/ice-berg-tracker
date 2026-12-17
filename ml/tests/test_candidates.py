"""The candidates of the improvement round beyond the plain baselines: what each one chooses
inside a fold, and that it chooses from the fold's fitting years only (rule F7)."""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pytest
from forecast_data import RANDOM_WEEKS, RANDOM_YEARS, changed_years, dense_table, random_table

from iceberg_forecast.candidates import (
    CandidateError,
    Climatology,
    History,
    Persistence,
    SecondRun,
    ShrunkPersistence,
    Sqrt,
    leave_one_year_out_climatology,
    mae_threshold,
    shown_for_absolute_error,
    shrink_weight,
)
from iceberg_forecast.features import cubes_by_year, feature_names, feature_rows
from iceberg_forecast.folds import FOLDS, Fold, fit_and_forecast
from iceberg_forecast.model import Settings, fit, fit_sqrt
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.scoring import poisson_deviance, scorable

FOLD_2023 = FOLDS[0]
FITTING_YEARS = FOLD_2023.fitting_years
# On the random table the square-root model has the least deviance on 2022 with the middle
# settings.
SMALL_GRID = (Settings(0.3, 6, 100), Settings(0.1, 3, 20), Settings(0.05, 2, 10))


@pytest.fixture(scope="module")
def table() -> pd.DataFrame:
    return random_table(1)


@dataclass
class KeepsHistory:
    """Keeps the history it is fitted on, and forecasts persistence."""

    histories: list[History] = field(default_factory=list)

    def fit(self, history: History) -> Persistence:
        self.histories.append(history)
        return Persistence()


def climatology_from(table: pd.DataFrame, years: list[int], week: int) -> tuple[pd.Series, float]:
    """Each cell's mean rate in weeks `week` to `week + 2` of `years`, and the region's."""
    window = table[table["iso_year"].isin(years) & table["iso_week"].between(week, week + 2)]
    return window.groupby("cell")["rate"].mean(), float(window["rate"].mean())


def leave_one_year_out(table: pd.DataFrame) -> pd.DataFrame:
    """The fitting years' rows with a rate this week and next, each with its climatology from the
    other fitting years, built from the table directly."""
    rate = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    rows = []
    for year in FITTING_YEARS:
        others = [other for other in FITTING_YEARS if other != year]
        for week in sorted(table.loc[table["iso_year"] == year, "iso_week"].unique()):
            by_cell, region = climatology_from(table, others, week)
            this_week = rate.loc[year, week]
            next_week = rate.loc[year].get(week + 1)
            if next_week is None:
                continue
            both = this_week.notna() & next_week.reindex(this_week.index).notna()
            for cell in this_week.index[both]:
                climatology = by_cell.get(cell, np.nan)
                rows.append(
                    {
                        "iso_year": year,
                        "iso_week": week,
                        "cell": cell,
                        "rate": this_week[cell],
                        "label": next_week[cell],
                        "climatology": region if np.isnan(climatology) else climatology,
                    }
                )
    return pd.DataFrame(rows)


def test_shrunk_persistence_weight_has_the_least_squared_error_leaving_one_year_out(table):
    weight = (
        fit_and_forecast(table, FOLD_2023, {"shrunk": ShrunkPersistence()}).fitted["shrunk"].weight
    )

    rows = leave_one_year_out(table)
    weights = np.linspace(0, 1, 2001)
    forecasts = np.outer(weights, rows["rate"]) + np.outer(1 - weights, rows["climatology"])
    squared_error = ((forecasts - rows["label"].to_numpy()) ** 2).sum(axis=1)
    assert 0 < weight < 1
    assert weight == pytest.approx(weights[np.argmin(squared_error)], abs=1 / 2000)
    chosen = weight * rows["rate"] + (1 - weight) * rows["climatology"]
    assert ((chosen - rows["label"]) ** 2).sum() <= squared_error.min()


def test_each_fitting_year_is_forecast_with_a_climatology_from_the_other_fitting_years():
    random = np.random.default_rng(7)
    only_2021 = {
        (int(row), int(col)) for row, col in zip(REGION_ROWS[::10], REGION_COLS[::10], strict=True)
    }
    table = dense_table(
        {year: RANDOM_WEEKS for year in RANDOM_YEARS},
        lambda year, week, row, col: (
            np.nan
            if ((row, col) in only_2021 and year != 2021) or random.random() < 0.3
            else float(random.gamma(0.4, 3.0))
        ),
    )
    keeper = KeepsHistory()
    fit_and_forecast(table, FOLD_2023, {"keeper": keeper})

    rows = leave_one_year_out_climatology(keeper.histories[0])

    expected = leave_one_year_out(table)
    both = rows.merge(expected, on=["iso_year", "iso_week", "cell"], suffixes=("", "_expected"))
    assert len(both) == len(rows) == len(expected)
    np.testing.assert_allclose(both["climatology"], both["climatology_expected"], rtol=1e-12)
    # The cells imaged in 2021 alone fall back to the region's mean of 2020 and 2022.
    fallback = both["cell"].isin([cell_name(*cell) for cell in only_2021])
    assert (fallback & (both["iso_year"] == 2021)).sum() > 0


def test_shrunk_persistence_forecasts_the_weighted_mix_of_persistence_and_climatology(table):
    forecasts = fit_and_forecast(
        table,
        FOLD_2023,
        {
            "shrunk": ShrunkPersistence(),
            "persistence": Persistence(),
            "climatology": Climatology(),
        },
    )

    weight = forecasts.fitted["shrunk"].weight
    scored = forecasts.scored
    np.testing.assert_allclose(
        scored["shrunk"],
        weight * scored["persistence"] + (1 - weight) * scored["climatology"],
        rtol=1e-12,
    )
    assert forecasts.fitted["shrunk"].chosen() == {
        "weight": weight,
        "zero_below": forecasts.fitted["shrunk"].zero_below,
    }


def test_F7_shrunk_persistence_chooses_from_the_fitting_years_only(table):
    later = changed_years(table, [2023, 2024, 2025, 2026], 6)
    probe = feature_rows(cubes_by_year(table), list(FITTING_YEARS), list(FITTING_YEARS))

    fitted = [
        fit_and_forecast(version, FOLD_2023, {"shrunk": ShrunkPersistence()}).fitted["shrunk"]
        for version in (table, later)
    ]

    original, after = fitted
    assert after.weight == original.weight
    assert after.zero_below == original.zero_below
    np.testing.assert_array_equal(after.predict(probe), original.predict(probe))


def test_shrunk_persistence_needs_two_fitting_years_to_leave_one_out(table):
    with pytest.raises(CandidateError, match="two of them"):
        fit_and_forecast(table, Fold((2022,), 2023), {"shrunk": ShrunkPersistence()})


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("persistence", 1.0),
        ("climatology", 0.0),
        ("beyond_persistence", 1.0),
        ("beyond_climatology", 0.0),
        ("between", 0.25),
    ],
)
def test_shrink_weight_is_the_least_squares_weight_clipped_to_0_and_1(label, expected):
    persistence = pd.Series([0.0, 2.0, 5.0, 1.0])
    climatology = pd.Series([1.0, 1.0, 1.0, 3.0])
    labels = {
        "persistence": persistence,
        "climatology": climatology,
        "beyond_persistence": 2 * persistence - climatology,
        "beyond_climatology": 2 * climatology - persistence,
        "between": 0.25 * persistence + 0.75 * climatology,
    }

    assert shrink_weight(labels[label], persistence, climatology) == pytest.approx(expected)


def test_shrink_weight_keeps_persistence_when_the_two_forecasts_agree_everywhere():
    same = pd.Series([0.0, 2.0, 5.0])

    assert shrink_weight(pd.Series([1.0, 1.0, 1.0]), same, same) == 1.0


def test_the_sqrt_model_fits_the_root_of_the_label_and_squares_its_forecast_back():
    rows = feature_rows(cubes_by_year(random_table(2)), [2020], [2020])
    # A label any tree splits exactly: 9 in the cells at or north of 52°N, 4 south of them.
    rows = rows[rows["label"].notna()].assign(
        label=lambda frame: np.where(frame["cell_lat"] >= 52, 9.0, 4.0)
    )
    features = feature_names(with_icedist=True)

    model = fit_sqrt(rows, features, Settings(0.1, 3, 200))

    # The regressor learned the root of each label, 3 or 2, and the forecast is its square.
    roots = model.regressor.predict(rows[features])
    np.testing.assert_allclose(roots, np.sqrt(rows["label"]), atol=0.01)
    np.testing.assert_allclose(model.predict(rows), np.minimum(roots**2, 9.0), rtol=1e-12)
    assert model.cap == 9.0
    assert model.chosen()["max_iter"] == 200


@pytest.mark.parametrize(
    ("candidate", "fit_with"), [(Sqrt, fit_sqrt), (SecondRun, fit)], ids=["sqrt", "second_run"]
)
def test_a_model_candidate_picks_settings_by_poisson_deviance_on_the_last_fitting_year(
    table, candidate, fit_with
):
    keeper = KeepsHistory()
    fit_and_forecast(table, FOLD_2023, {"keeper": keeper})
    history = keeper.histories[0]
    features = feature_names(with_icedist=True)
    picking = feature_rows(history.cubes, FITTING_YEARS, climatology_years=(2020, 2021))
    train = picking[picking["iso_year"].isin([2020, 2021]) & picking["label"].notna()]
    select = scorable(picking[picking["iso_year"] == 2022])
    deviance = {
        settings: poisson_deviance(
            select["label"], fit_with(train, features, settings).predict(select)
        )
        for settings in SMALL_GRID
    }

    model = candidate(SMALL_GRID).fit(history)

    assert len(set(deviance.values())) == len(SMALL_GRID)
    assert model.settings == min(SMALL_GRID, key=deviance.__getitem__)
    refit = fit_with(history.rows, features, model.settings)
    np.testing.assert_array_equal(model.predict(select), refit.predict(select))


def test_F7_sqrt_chooses_and_fits_on_the_fitting_years_only(table):
    later = changed_years(table, [2023, 2024, 2025, 2026], 8)
    probe = feature_rows(cubes_by_year(table), list(FITTING_YEARS), list(FITTING_YEARS))

    fitted = [
        fit_and_forecast(version, FOLD_2023, {"sqrt": Sqrt(SMALL_GRID)}).fitted["sqrt"]
        for version in (table, later)
    ]

    original, after = fitted
    assert after.settings == original.settings
    assert after.cap == original.cap
    np.testing.assert_array_equal(after.predict(probe), original.predict(probe))


def test_the_mae_threshold_is_the_lowest_with_the_least_absolute_error_of_every_threshold():
    random = np.random.default_rng(9)
    label = np.where(random.random(400) < 0.8, 0.0, random.gamma(0.5, 6.0, 400))
    # A forecast that follows the label, with noise that is all a label of 0 gets.
    forecast = np.round(0.7 * label + random.gamma(0.5, 0.6, 400), 1)

    threshold = mae_threshold(label, forecast)

    def mae(cut: float) -> float:
        return float(np.mean(np.abs(shown_for_absolute_error(forecast, cut) - label)))

    every = [0.0, *np.unique(forecast), np.nextafter(forecast.max(), np.inf)]
    least = min(mae(cut) for cut in every)
    assert mae(threshold) == pytest.approx(least, abs=1e-12)
    assert threshold == min(cut for cut in every if mae(cut) <= least + 1e-12)
    assert 0 < threshold < forecast.max()


@pytest.mark.parametrize(
    ("label", "forecast", "expected"),
    [
        # A forecast right everywhere shows nothing as 0.
        ([0.0, 1.0, 3.0], [0.0, 1.0, 3.0], 0.0),
        # With no bergs at all, every forecast is best shown as 0.
        ([0.0, 0.0, 0.0], [0.5, 1.0, 3.0], float(np.nextafter(3.0, np.inf))),
        # Only the small forecast over a label of 0 is better as 0.
        ([0.0, 1.0, 3.0], [0.2, 1.0, 3.0], 1.0),
    ],
)
def test_the_mae_threshold_at_its_edges(label, forecast, expected):
    assert mae_threshold(label, forecast) == expected


def test_shrunk_persistence_chooses_its_threshold_by_absolute_error_on_the_fitting_years(table):
    keeper = KeepsHistory()
    fit_and_forecast(table, FOLD_2023, {"keeper": keeper})
    history = keeper.histories[0]

    fitted = ShrunkPersistence().fit(history)

    rows = leave_one_year_out_climatology(history)
    forecast = fitted.weight * rows["rate"] + (1 - fitted.weight) * rows["climatology"]
    assert fitted.zero_below == mae_threshold(rows["label"], forecast)
    assert fitted.zero_below > 0
