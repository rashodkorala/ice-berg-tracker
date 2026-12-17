import numpy as np
import pandas as pd
import pytest
from forecast_data import dense_table

from iceberg_forecast.features import (
    BASE_FEATURES,
    ICEDIST_FEATURES,
    cubes_by_year,
    feature_names,
    feature_rows,
    icedist_available,
)
from iceberg_forecast.region import REGION_COLS, REGION_ROWS

WEEKS = range(10, 15)
NOT_IMAGED = {(2025, 12, 11, 11), (2025, 11, 10, 10)}


def known_rate(year: int, week: int, row: int, col: int) -> float:
    """A rate that names its cell and week, with two cell-weeks not imaged."""
    if (year, week, row, col) in NOT_IMAGED:
        return np.nan
    return (year - 2024) * 100 + week + row / 10 + col / 100


def row_of(rows: pd.DataFrame, year: int, week: int, row: int, col: int) -> dict:
    match = rows[
        (rows["iso_year"] == year)
        & (rows["iso_week"] == week)
        & (rows["row"] == row)
        & (rows["col"] == col)
    ]
    assert len(match) == 1
    return match.iloc[0].to_dict()


def test_F6_features_of_a_row_from_its_week_and_the_weeks_before():
    table = dense_table({2024: WEEKS, 2025: WEEKS}, known_rate)

    rows = feature_rows(cubes_by_year(table), [2025], climatology_years=[2024, 2025])

    row = row_of(rows, 2025, 12, 10, 10)
    assert row["rate"] == pytest.approx(112 + 1.0 + 0.1)
    assert np.isnan(row["rate_lag1"])
    assert row["rate_lag2"] == pytest.approx(110 + 1.1)
    assert row["looks"] == 1.0
    # The 8 cells around (10, 10) at week 12 but (11, 11), which was not imaged.
    around = [(9, 9), (9, 10), (9, 11), (10, 9), (10, 11), (11, 9), (11, 10)]
    offsets = sum(r / 10 + c / 100 for r, c in around)
    assert row["neighbours_rate"] == pytest.approx(112 + offsets / 7)
    # North-west, north and north-east, with north-east (11, 11) not imaged.
    assert row["north_rate"] == pytest.approx(112 + 1.1 + (0.09 + 0.10) / 2)
    assert row["north_rate_lag1"] == pytest.approx(111 + 1.2)
    assert row["south_rate"] == pytest.approx(112 + 0.9 + 0.1)
    assert row["iso_week"] == 12
    assert (row["cell_lat"], row["cell_lon"]) == (48.0, -56.0)
    # Weeks 12, 13 and 14 of 2024, the only other year.
    assert row["climatology_rate"] == pytest.approx(13 + 1.1)
    assert row["label"] == pytest.approx(113 + 1.1)
    assert row["label_looks"] == 1.0
    assert row["icedist_median_km"] == 40.0


def test_F6_a_rows_label_looks_are_the_looks_of_the_week_after():
    table = dense_table({2025: WEEKS}, known_rate)
    week_13 = table["iso_week"] == 13
    table.loc[week_13, "looks"] = 3.0

    rows = feature_rows(cubes_by_year(table), [2025], climatology_years=[2025])

    row = row_of(rows, 2025, 12, 10, 10)
    assert (row["looks"], row["label_looks"]) == (1.0, 3.0)


def test_region_and_season_means_cover_every_imaged_cell():
    table = dense_table({2025: WEEKS}, lambda year, week, row, col: float(week))

    rows = feature_rows(cubes_by_year(table), [2025], climatology_years=[2025])

    row = row_of(rows, 2025, 12, 0, 10)
    assert row["region_rate"] == 12.0
    assert row["season_region_rate"] == pytest.approx(11.0)
    # No other year: no climatology.
    assert np.isnan(row["climatology_rate"])


def test_a_neighbour_in_a_part_left_out_is_left_out_of_a_mean_as_one_off_the_grid_is():
    table = dense_table({2025: WEEKS}, lambda year, week, row, col: week + row / 10 + col / 100)

    rows = feature_rows(cubes_by_year(table), [2025], climatology_years=[2025])

    assert len(rows) == len(WEEKS) * 592
    assert not ((rows["cell_lat"] >= 57.0) & (rows["cell_lon"] >= -55.0)).any()
    assert not ((rows["cell_lat"] <= 49.5) & (rows["cell_lon"] <= -61.0)).any()
    # 50.0N 61.0W: of the three cells south of it, 49.5N 62.0W and 49.5N 61.0W are in the
    # Gulf part left out, and 49.5N 60.0W is in the region.
    row = row_of(rows, 2025, 12, 14, 5)
    assert row["south_rate"] == pytest.approx(12 + 1.3 + 0.06)
    # 56.5N 55.0W: its north and north-east neighbours, 57.0N 55.0W and 57.0N 54.0W, are in
    # the corner.
    row = row_of(rows, 2025, 12, 27, 11)
    around = [(26, 10), (26, 11), (26, 12), (27, 10), (27, 12), (28, 10)]
    assert row["neighbours_rate"] == pytest.approx(
        12 + sum(r / 10 + c / 100 for r, c in around) / 6
    )
    assert row["north_rate"] == pytest.approx(12 + 2.8 + 0.10)
    # 60.5N 56.0W: no cell north of it on the grid and none east of it in the region.
    row = row_of(rows, 2025, 12, 35, 10)
    around = [(34, 9), (34, 10), (35, 9)]
    assert row["neighbours_rate"] == pytest.approx(
        12 + sum(r / 10 + c / 100 for r, c in around) / 3
    )
    assert np.isnan(row["north_rate"])
    # The region mean is over the region's cells.
    assert row["region_rate"] == pytest.approx(
        12 + REGION_ROWS.mean() / 10 + REGION_COLS.mean() / 100
    )


def test_F6_changing_later_weeks_does_not_change_a_rows_features():
    random = np.random.default_rng(6)
    table = dense_table(
        {2024: range(10, 20), 2025: range(10, 20)},
        lambda *_: np.nan if random.random() < 0.2 else float(random.gamma(0.5, 2.0)),
    )
    later = (table["iso_year"] == 2025) & (table["iso_week"] > 14)
    changed = table.copy()
    changed.loc[later, "rate"] = changed.loc[later, "rate"].fillna(0.5) * 3 + 1
    changed.loc[later, "looks"] = 2.5
    changed.loc[later, "icedist_median_km"] = 1.0

    def rows_up_to_week_14(t: pd.DataFrame) -> pd.DataFrame:
        rows = feature_rows(cubes_by_year(t), [2025], climatology_years=[2024, 2025])
        return rows[rows["iso_week"] <= 14]

    before, after = rows_up_to_week_14(table), rows_up_to_week_14(changed)
    features = feature_names(with_icedist=True)
    pd.testing.assert_frame_equal(before[features], after[features])
    # Only the label of week 14, week 15's rate, moves.
    week_14 = after["iso_week"] == 14
    assert (after.loc[week_14, "label"] != before.loc[week_14, "label"]).all()
    pd.testing.assert_series_equal(before.loc[~week_14, "label"], after.loc[~week_14, "label"])


def test_F7_a_rows_climatology_comes_only_from_other_years():
    random = np.random.default_rng(7)
    table = dense_table(
        {2023: WEEKS, 2024: WEEKS, 2025: WEEKS},
        lambda *_: float(random.gamma(0.5, 2.0)),
    )
    own_year_changed = table.copy()
    own_year_changed.loc[own_year_changed["iso_year"] == 2024, "rate"] += 5.0
    other_year_changed = table.copy()
    other_year_changed.loc[other_year_changed["iso_year"] == 2023, "rate"] += 5.0

    def climatology_2024(t: pd.DataFrame) -> pd.Series:
        rows = feature_rows(cubes_by_year(t), [2024], climatology_years=[2023, 2024])
        return rows["climatology_rate"]

    pd.testing.assert_series_equal(climatology_2024(table), climatology_2024(own_year_changed))
    assert (climatology_2024(other_year_changed) - climatology_2024(table)).dropna().gt(4.9).all()


def test_F9_icedist_features_are_left_out_when_a_year_has_no_icedist():
    table = dense_table({2024: WEEKS, 2025: WEEKS}, known_rate)
    assert icedist_available(table)

    table.loc[table["iso_year"] == 2024, ["icedist_median_km", "ice_edge_share"]] = np.nan

    assert not icedist_available(table)
    assert feature_names(with_icedist=False) == list(BASE_FEATURES)
    assert set(ICEDIST_FEATURES) <= set(feature_names(with_icedist=True))
