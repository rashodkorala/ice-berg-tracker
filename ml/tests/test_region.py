from datetime import UTC, datetime

import pandas as pd

from iceberg_forecast.region import (
    GRID_COLS,
    GRID_ROWS,
    REGION_COLS,
    REGION_MASK,
    REGION_ROWS,
    Week,
    cell_boxes,
    cell_col,
    cell_name,
    cell_row,
    in_region,
    week_keys,
)


def test_grid_cuts_the_box_into_half_degree_by_one_degree_cells():
    assert (GRID_ROWS, GRID_COLS) == (36, 21)
    boxes = cell_boxes([0, 35], [0, 20])
    assert boxes[0].bounds == (-66.0, 43.0, -65.0, 43.5)
    assert boxes[1].bounds == (-46.0, 60.5, -45.0, 61.0)


def test_region_leaves_out_the_cells_at_or_north_of_57N_and_at_or_east_of_55W():
    names = {cell_name(row, col) for row, col in zip(REGION_ROWS, REGION_COLS, strict=True)}

    # 8 rows from 57.0N to 60.5N by 10 columns from 55.0W to 46.0W.
    assert len(names) == 36 * 21 - 8 * 10 == int(REGION_MASK.sum())
    assert "57.0N 55.0W" not in names
    assert "60.5N 46.0W" not in names
    # Each side of the 57N edge, and each side of the 55W edge.
    assert "56.5N 55.0W" in names
    assert "56.5N 46.0W" in names
    assert "57.0N 56.0W" in names
    assert "60.5N 56.0W" in names


def test_a_point_on_the_corner_edges_is_in_the_corner():
    lat, lon = zip(
        (57.0, -55.0),
        (60.999, -45.001),
        (56.9999, -55.0),
        (57.0, -55.0001),
        (56.9999, -45.001),
        (60.999, -55.0001),
        (61.0, -60.0),
        strict=True,
    )

    assert in_region(lat, lon).tolist() == [False, False, True, True, True, True, False]


def test_a_point_belongs_to_the_cell_whose_south_west_corner_is_at_or_below_it():
    assert cell_row([43.0, 43.4999, 43.5, 60.999]).tolist() == [0, 0, 1, 35]
    assert cell_col([-66.0, -65.0001, -65.0, -45.001]).tolist() == [0, 0, 1, 20]
    assert cell_name(int(cell_row(47.7)), int(cell_col(-52.3))) == "47.5N 53.0W"


def test_iso_weeks_run_monday_to_monday_in_utc():
    week = Week(2026, 1)

    assert week.start == datetime(2025, 12, 29, tzinfo=UTC)
    assert week.end == datetime(2026, 1, 5, tzinfo=UTC)
    assert Week(2020, 53).plus(1) == Week(2021, 1)
    assert Week.of(datetime(2026, 1, 4, 23, 59, tzinfo=UTC)) == Week(2026, 1)
    moments = pd.Series(pd.to_datetime(["2026-01-04 23:59", "2026-01-05 00:00"], utc=True))
    assert week_keys(moments).to_numpy().tolist() == [[2026, 1], [2026, 2]]
