import pandas as pd
import pytest
import shapely

from iceberg_forecast.coverage import pass_looks, pass_starts
from iceberg_forecast.region import cell_col, cell_row


def frame_times(*texts: str) -> pd.Series:
    return pd.Series(pd.to_datetime(list(texts), utc=True))


def test_a_pass_is_a_run_of_frames_less_than_20_minutes_apart():
    times = frame_times(
        "2024-05-01 10:00:00",
        "2024-05-01 10:00:25",
        "2024-05-01 10:19:50",
        # 20 minutes after the frame before: a new pass.
        "2024-05-01 10:39:50",
        "2024-05-01 21:00:00",
    )

    starts = pass_starts(times.sample(frac=1, random_state=1)).sort_index()

    assert (
        starts.tolist()
        == frame_times(
            "2024-05-01 10:00:00",
            "2024-05-01 10:00:00",
            "2024-05-01 10:00:00",
            "2024-05-01 10:39:50",
            "2024-05-01 21:00:00",
        ).tolist()
    )


def test_a_cell_imaged_by_overlapping_frames_of_one_pass_is_one_look():
    start = pd.Timestamp("2024-05-01 10:00:00", tz="UTC")
    later = pd.Timestamp("2024-05-01 21:00:00", tz="UTC")
    frames = pd.DataFrame(
        {
            "geometry": [
                # Two frames of one pass, both over the cell 50.0N 50.0W, overlapping.
                shapely.box(-50.0, 50.0, -49.0, 50.4),
                shapely.box(-50.0, 50.2, -49.0, 50.5),
                # Half of the cell 47.0N 55.0W, in a second pass.
                shapely.box(-55.0, 47.0, -54.5, 47.5),
            ],
            "pass_start": [start, start, later],
        }
    )

    looks = pass_looks(frames)

    by_cell = {
        (row.pass_start, row.row, row.col): row.look for row in looks.itertuples(index=False)
    }
    assert by_cell == {
        (start, int(cell_row(50.0)), int(cell_col(-50.0))): pytest.approx(1.0),
        (later, int(cell_row(47.0)), int(cell_col(-55.0))): pytest.approx(0.5),
    }


def test_a_pass_over_the_cut_corner_looks_only_at_cells_of_the_region():
    start = pd.Timestamp("2024-05-01 10:00:00", tz="UTC")
    # The four cells that meet at 57N 55W; 57.0N 55.0W is in the corner.
    frames = pd.DataFrame(
        {"geometry": [shapely.box(-56.0, 56.5, -54.0, 57.5)], "pass_start": [start]}
    )

    looks = pass_looks(frames)

    assert sorted(zip(looks["row"], looks["col"], strict=True)) == [
        (int(cell_row(56.5)), int(cell_col(-56.0))),
        (int(cell_row(56.5)), int(cell_col(-55.0))),
        (int(cell_row(57.0)), int(cell_col(-56.0))),
    ]
