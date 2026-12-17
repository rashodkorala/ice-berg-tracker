import json
from datetime import UTC, datetime

import pandas as pd
import pyarrow.parquet as pq
import pytest
import shapely
from forecast_data import Dot, detections, moved, write_extracted

from iceberg_forecast.fetch import Month, month_files
from iceberg_forecast.region import Week
from iceberg_forecast.sources import SourceError, Window
from iceberg_forecast.table import build, used_weeks

CELL = (50.0, -50.0)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def window(start: str, end: str) -> Window:
    return Window(start=at(start), end=at(end))


def no_targets(tmp_path):
    path = tmp_path / "fixed_targets.json"
    path.write_text(json.dumps({"format_version": 1, "parameters": {}, "targets": []}))
    return path


def read_table(out_dir, variant="all_detections") -> pd.DataFrame:
    return pq.read_table(out_dir / "table" / f"cell_weeks_{variant}.parquet").to_pandas()


def cell_week(table: pd.DataFrame, cell: str, week: Week) -> dict:
    rows = table[
        (table["cell"] == cell)
        & (table["iso_year"] == week.iso_year)
        & (table["iso_week"] == week.iso_week)
    ]
    assert len(rows) == 1
    return rows.iloc[0].to_dict()


def test_F10_weeks_lie_inside_the_window_from_1_february_or_the_first_zip_to_the_last_zip():
    weeks = used_weeks(
        {
            # Files reach back to January; the window starts on 1 February, a Monday in 2021.
            2021: window("2021-01-25 08:35", "2021-08-31 09:12"),
            # The first file of 2020 starts on Tuesday 25 February.
            2020: window("2020-02-25 09:21", "2020-08-31 09:03"),
        }
    )

    by_year = {year: [w for w in weeks if w.iso_year == year] for year in (2020, 2021)}
    assert (by_year[2020][0], by_year[2020][-1]) == (Week(2020, 10), Week(2020, 35))
    assert by_year[2020][0].start == at("2020-03-02 00:00")
    # Week 35 of 2020 ends on Monday 31 August 00:00, before the last file's 09:03.
    assert by_year[2020][-1].end == at("2020-08-31 00:00")
    assert (by_year[2021][0], by_year[2021][-1]) == (Week(2021, 5), Week(2021, 34))
    assert len(by_year[2021]) == 30


def test_F10_a_week_that_ends_after_the_last_file_is_not_used():
    weeks = used_weeks({2026: window("2026-01-25 20:27", "2026-08-30 23:59")})

    assert weeks[-1] == Week(2026, 34)
    assert weeks[-1].end == at("2026-08-24 00:00")


def test_F5_a_frame_and_detection_carried_by_two_months_count_once(tmp_path):
    # A pass on Thursday 30 April 2026 whose frame April's files carry the west part of and
    # May's files the east part of, each with the pass's one berg.
    imaged = at("2026-04-30 09:30")
    berg = Dot(imaged, *moved(*CELL, north_m=10_000, east_m=10_000), ais_km=40.0)
    write_extracted(
        tmp_path,
        Month(2026, 4),
        [berg],
        {imaged: shapely.box(-50.0, 50.0, -49.5, 50.5)},
        [("202604230900", "202604300930")],
    )
    write_extracted(
        tmp_path,
        Month(2026, 5),
        [berg],
        {imaged: shapely.box(-49.6, 50.0, -49.0, 50.5)},
        [("202604300930", "202605070930")],
    )

    build(tmp_path, no_targets(tmp_path))

    row = cell_week(read_table(tmp_path), "50.0N 50.0W", Week(2026, 18))
    assert (row["looks"], row["dots"], row["rate"]) == (pytest.approx(1.0), 1, pytest.approx(1.0))
    # The berg is one detection before any rule runs, so rule F2 has nothing to merge.
    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    per_year = summary["variants"]["all_detections"]["per_year"]["2026"]
    assert per_year["detections_in_used_weeks"] == 1
    assert per_year["dropped"]["F2_same_berg"] == 0


def test_F3_and_F7_2026_detections_cannot_make_a_spot_fixed_in_the_table(tmp_path):
    # One spot imaged on two dates in 2025 and two in 2026: four dates in two years only when
    # 2026 counts.
    spot = moved(*CELL, north_m=10_000, east_m=10_000)
    for month, days, zip_window in (
        (Month(2025, 4), ("2025-04-01", "2025-04-09"), ("202503250900", "202504150930")),
        (Month(2026, 5), ("2026-05-01", "2026-05-20"), ("202604260900", "202605250930")),
    ):
        times = [at(f"{day} 09:30") for day in days]
        write_extracted(
            tmp_path,
            month,
            [Dot(time, *spot) for time in times],
            {time: shapely.box(-50.0, 50.0, -49.0, 50.5) for time in times},
            [zip_window],
        )

    build(tmp_path, no_targets(tmp_path))

    table = read_table(tmp_path)
    for week in (Week(2025, 14), Week(2025, 15), Week(2026, 18), Week(2026, 21)):
        assert cell_week(table, "50.0N 50.0W", week)["dots"] == 1
    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    assert summary["fixed_spots"] == 0


def test_rate_is_null_below_half_a_look_and_dots_still_count(tmp_path):
    first = at("2026-03-04 09:30")
    second = at("2026-03-11 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        [
            Dot(first, *moved(*CELL, north_m=5_000, east_m=5_000)),
            Dot(first, *moved(*CELL, north_m=15_000, east_m=5_000)),
            Dot(second, *moved(*CELL, north_m=5_000, east_m=5_000)),
        ],
        {
            # 0.49 of the cell, then exactly half of it.
            first: shapely.box(-50.0, 50.0, -49.51, 50.5),
            second: shapely.box(-50.0, 50.0, -49.5, 50.5),
        },
        [("202603010900", "202603080930"), ("202603090900", "202603160930")],
    )

    build(tmp_path, no_targets(tmp_path))

    table = read_table(tmp_path)
    not_imaged = cell_week(table, "50.0N 50.0W", Week(2026, 10))
    assert (not_imaged["looks"], not_imaged["dots"]) == (pytest.approx(0.49), 2)
    assert pd.isna(not_imaged["rate"])
    half = cell_week(table, "50.0N 50.0W", Week(2026, 11))
    assert (half["looks"], half["dots"], half["rate"]) == (
        pytest.approx(0.5),
        1,
        pytest.approx(2.0),
    )
    # Every cell of the region in every used week has a row; a cell no pass imaged has no rate.
    assert len(table) == 2 * 592
    assert table[table["looks"] == 0]["rate"].isna().all()


def test_the_table_leaves_out_the_corner_at_or_north_of_57N_and_at_or_east_of_55W(tmp_path):
    imaged = at("2026-03-04 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        [
            # On the corner's south-west point, on its south edge and on its west edge: in the
            # corner.
            Dot(imaged, 57.0, -55.0),
            Dot(imaged, 57.0, -54.5),
            Dot(imaged, 57.4, -55.0),
            # Just south of the south edge and just west of the west edge: in the region.
            Dot(imaged, 56.9999, -54.5),
            Dot(imaged, 57.4, -55.0001),
        ],
        # One pass over the four cells that meet at 57N 55W.
        {imaged: shapely.box(-56.0, 56.5, -54.0, 57.5)},
        [("202603010900", "202603090930")],
    )

    build(tmp_path, no_targets(tmp_path))

    table = read_table(tmp_path)
    assert len(table) == 592
    assert "57.0N 55.0W" not in set(table["cell"])
    assert not ((table["cell_lat"] >= 57.0) & (table["cell_lon"] >= -55.0)).any()
    week = Week(2026, 10)
    for cell in ("56.5N 55.0W", "57.0N 56.0W"):
        row = cell_week(table, cell, week)
        assert (row["looks"], row["dots"]) == (pytest.approx(1.0), 1)
    assert cell_week(table, "56.5N 56.0W", week)["dots"] == 0
    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    assert (summary["region"]["cells"], summary["region"]["cells_left_out"]) == (592, 164)
    per_year = summary["variants"]["all_detections"]["per_year"]["2026"]
    assert (per_year["detections_in_used_weeks"], per_year["total_dots"]) == (2, 2)


def test_the_table_leaves_out_the_gulf_at_or_west_of_61W_and_at_or_south_of_49_5N(tmp_path):
    imaged = at("2026-03-04 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        [
            # In the cell 49.5N 61.0W, just inside its north-east corner and in its middle.
            Dot(imaged, 49.9999, -60.0001),
            Dot(imaged, 49.75, -60.5),
            # On the part's north edge and on its east edge: in the region.
            Dot(imaged, 50.0, -60.5),
            Dot(imaged, 49.75, -60.0),
        ],
        # One pass over the four cells that meet at 50N 60W.
        {imaged: shapely.box(-61.0, 49.5, -59.0, 50.5)},
        [("202603010900", "202603090930")],
    )

    build(tmp_path, no_targets(tmp_path))

    table = read_table(tmp_path)
    assert len(table) == 592
    assert "49.5N 61.0W" not in set(table["cell"])
    assert not ((table["cell_lat"] <= 49.5) & (table["cell_lon"] <= -61.0)).any()
    week = Week(2026, 10)
    for cell in ("50.0N 61.0W", "49.5N 60.0W"):
        row = cell_week(table, cell, week)
        assert (row["looks"], row["dots"]) == (pytest.approx(1.0), 1)
    assert cell_week(table, "50.0N 60.0W", week)["dots"] == 0
    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    per_year = summary["variants"]["all_detections"]["per_year"]["2026"]
    assert (per_year["detections_in_used_weeks"], per_year["total_dots"]) == (2, 2)


def test_F9_extracted_file_without_a_column_stops_the_table_naming_file_and_column(tmp_path):
    imaged = at("2026-03-04 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        [Dot(imaged, *CELL)],
        {imaged: shapely.box(-50.0, 50.0, -49.0, 50.5)},
        [("202602250900", "202603040930")],
    )
    files = month_files(tmp_path, Month(2026, 3))
    pq.write_table(pq.read_table(files.detections).drop_columns(["ais_km"]), files.detections)

    with pytest.raises(SourceError) as error:
        build(tmp_path, no_targets(tmp_path))

    assert files.detections.name in str(error.value)
    assert "ais_km" in str(error.value)


def write_month(out_dir, month: Month, zip_windows) -> None:
    """A fetched month with one berg, imaged on the 10th, in a frame over CELL."""
    imaged = at(f"{month.year}-{month.month:02d}-10 09:30")
    write_extracted(
        out_dir,
        month,
        [Dot(imaged, *moved(*CELL, north_m=10_000, east_m=10_000))],
        {imaged: shapely.box(-50.0, 50.0, -49.0, 50.5)},
        zip_windows,
    )


def test_F11_a_month_missing_between_fetched_months_stops_the_table_naming_it(tmp_path):
    write_month(tmp_path, Month(2026, 2), [("202602030900", "202602280900")])
    write_month(tmp_path, Month(2026, 4), [("202603250900", "202604300900")])

    with pytest.raises(SourceError) as error:
        build(tmp_path, no_targets(tmp_path))

    assert "2026-03" in str(error.value)
    assert "iceberg_forecast.fetch --years 2026 --months 2-4" in str(error.value)
    assert not (tmp_path / "table").exists()


def test_F11_a_done_file_that_names_no_zip_stops_the_table_naming_the_month(tmp_path):
    write_month(tmp_path, Month(2026, 2), [("202602030900", "202602280900")])
    write_month(tmp_path, Month(2026, 3), [])

    with pytest.raises(SourceError) as error:
        build(tmp_path, no_targets(tmp_path))

    assert "2026-03" in str(error.value)
    assert "iw_202603.done" in str(error.value)
    assert not (tmp_path / "table").exists()


def test_F11_days_without_a_file_inside_a_fetched_month_leave_their_weeks_unimaged(tmp_path):
    # March 2026 has files for its first and its last week only.
    first, last = at("2026-03-04 09:30"), at("2026-03-25 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        [
            Dot(first, *moved(*CELL, north_m=10_000, east_m=10_000)),
            Dot(last, *moved(*CELL, north_m=10_000, east_m=10_000)),
        ],
        {
            first: shapely.box(-50.0, 50.0, -49.0, 50.5),
            last: shapely.box(-50.0, 50.0, -49.0, 50.5),
        },
        [("202603010900", "202603080930"), ("202603240900", "202603310930")],
    )

    build(tmp_path, no_targets(tmp_path))

    table = read_table(tmp_path)
    for week in (Week(2026, 10), Week(2026, 13)):
        row = cell_week(table, "50.0N 50.0W", week)
        assert (row["looks"], row["dots"], row["rate"]) == (1.0, 1, 1.0)
    for week in (Week(2026, 11), Week(2026, 12)):
        row = cell_week(table, "50.0N 50.0W", week)
        assert (row["looks"], row["dots"]) == (0.0, 0)
        assert pd.isna(row["rate"])


def test_summary_marks_each_years_era_and_gives_the_null_ship_distance_share(tmp_path):
    for year, ais_km in ((2023, None), (2024, 30.0)):
        imaged = at(f"{year}-03-08 09:30")
        write_extracted(
            tmp_path,
            Month(year, 3),
            [Dot(imaged, *CELL, ais_km=ais_km)],
            {imaged: shapely.box(-50.0, 50.0, -49.0, 50.5)},
            [(f"{year}02280900", f"{year}03200930")],
        )

    build(tmp_path, no_targets(tmp_path))

    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    per_year = summary["variants"]["all_detections"]["per_year"]
    assert per_year["2023"]["era"] == "before_detector_change"
    assert per_year["2024"]["era"] == "after_detector_change"
    assert (per_year["2023"]["null_ais_km_share"], per_year["2024"]["null_ais_km_share"]) == (
        1.0,
        0.0,
    )
    assert per_year["2024"]["total_dots"] == 1


def test_the_summary_counts_the_region_only_and_gives_imaged_weeks_and_satellite_shares(tmp_path):
    first, second = at("2026-03-04 09:30"), at("2026-03-18 09:30")
    in_region = [
        Dot(first, *moved(*CELL, north_m=5_000, east_m=5_000), ais_km=30.0),
        Dot(first, *moved(*CELL, north_m=15_000, east_m=5_000), ais_km=30.0),
        Dot(second, *moved(*CELL, north_m=5_000, east_m=5_000), ais_km=30.0),
        Dot(second, *moved(*CELL, north_m=15_000, east_m=5_000), ais_km=None, icedist_km=None),
    ]
    # Off south-west Greenland, in the corner left out of the region, none with a ship or
    # ice edge distance.
    in_corner = [Dot(first, 58.0 + i / 10, -50.0, ais_km=None, icedist_km=None) for i in range(4)]
    dots = detections(in_region + in_corner)
    dots["sat"] = ["Sentinel-1C"] * 3 + ["Sentinel-1D"] + ["Sentinel-1A"] * 4
    frame = shapely.box(-50.0, 50.0, -49.0, 50.5)
    write_extracted(
        tmp_path,
        Month(2026, 3),
        dots,
        {first: frame, second: frame},
        [("202603010900", "202603310930")],
    )

    build(tmp_path, no_targets(tmp_path))

    summary = json.loads((tmp_path / "table" / "summary.json").read_text())
    per_year = summary["variants"]["all_detections"]["per_year"]["2026"]
    # Weeks 10 to 13 are used, and passes imaged weeks 10 and 12.
    assert (per_year["weeks_used"], per_year["weeks_with_any_look"]) == (4, 2)
    assert (per_year["detections_in_used_weeks"], per_year["total_dots"]) == (4, 4)
    assert per_year["null_ais_km_share"] == 0.25
    assert per_year["null_icedist_km_share"] == 0.25
    assert per_year["counted_dots_share_by_sat"] == {"Sentinel-1C": 0.75, "Sentinel-1D": 0.25}
    assert "outside_region" not in per_year["dropped"]
