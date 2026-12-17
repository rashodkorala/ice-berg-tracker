"""The satellite sensitivity run, on made-up extracted months."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
import shapely
from forecast_data import Dot, detections, moved, write_extracted

from iceberg_forecast.fetch import Month
from iceberg_forecast.raw import DETECTIONS_SCHEMA
from iceberg_forecast.region import (
    CELL_HEIGHT_DEG,
    CELL_WIDTH_DEG,
    FETCH_BOX,
    REGION_COLS,
    REGION_ROWS,
    Week,
    cell_col,
    cell_row,
    cell_south,
    cell_west,
)
from iceberg_forecast.satellites import (
    SatelliteError,
    check_split,
    rescaled,
    rescore,
    run,
    split_by_satellite,
)
from iceberg_forecast.table import Variant, build, read_inputs, read_table, table_path

ML_DIR = Path(__file__).resolve().parents[1]
CELL = (50.0, -50.0)
TARGETS = {"format_version": 1, "targets": [{"latitude": 10.0, "longitude": 10.0}]}


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def with_satellites(dots: list[Dot], satellites: list[str | None]) -> pd.DataFrame:
    return detections(dots).assign(sat=satellites)


def fixed_targets(directory: Path) -> Path:
    path = directory / "fixed_targets.json"
    path.write_text(json.dumps(TARGETS))
    return path


def satellite_looks(directory: Path) -> pd.DataFrame:
    return split_by_satellite(read_inputs(directory, fixed_targets(directory))).looks


def test_a_frame_without_detections_takes_the_satellite_of_the_nearest_frame_of_its_pass(
    tmp_path,
):
    # One pass of four frames, each over its own cell: Sentinel-1A, then Sentinel-1D minutes
    # later, as from 17 April 2026. Only the first and last frames hold detections.
    times = [at(t) for t in ("2026-03-04 10:00:00", "2026-03-04 10:00:25", "2026-03-04 10:03:35")]
    times.append(at("2026-03-04 10:04:00"))
    wests = [-52.0, -51.0, -50.0, -49.0]
    write_extracted(
        tmp_path,
        Month(2026, 3),
        with_satellites(
            [Dot(times[0], 50.2, -51.7), Dot(times[3], 50.2, -48.7)],
            ["Sentinel-1A", "Sentinel-1D"],
        ),
        {
            time: shapely.box(west, 50.0, west + 1.0, 50.5)
            for time, west in zip(times, wests, strict=True)
        },
        [("202603010900", "202603090930")],
    )

    looks = satellite_looks(tmp_path)

    by_west = dict(zip(cell_west(looks["col"]).tolist(), looks["satellite"], strict=True))
    assert by_west == {
        -52.0: "Sentinel-1A",
        -51.0: "Sentinel-1A",
        -50.0: "Sentinel-1D",
        -49.0: "Sentinel-1D",
    }
    assert looks["look"].tolist() == pytest.approx([1.0] * 4)
    assert looks["shared"].all()
    assert looks.groupby("satellite")["satellite_pass"].nunique().to_dict() == {
        "Sentinel-1A": 1,
        "Sentinel-1D": 1,
    }


def test_the_dots_split_by_satellite_sum_to_the_table_dots_in_every_cell_week(tmp_path):
    single = at("2026-03-04 09:30")
    first, second = at("2026-03-11 09:30"), at("2026-03-11 09:34")
    berg = moved(*CELL, north_m=10_000, east_m=10_000)
    dots = [
        Dot(single, *berg),
        # Rule F2 keeps one of these two.
        Dot(single, *moved(*berg, north_m=50)),
        Dot(single, *moved(*CELL, north_m=30_000, east_m=50_000)),
        # A detection that names no satellite, in a frame whose other detection names one.
        Dot(single, *moved(*CELL, north_m=20_000, east_m=20_000)),
        # In the corner left out of the region.
        Dot(single, 58.0, -50.0),
        Dot(first, *moved(*CELL, north_m=5_000, east_m=5_000)),
        Dot(second, *moved(*CELL, north_m=-20_000, east_m=5_000)),
        Dot(second, *moved(*CELL, north_m=-20_000, east_m=90_000)),
    ]
    satellites = ["Sentinel-1C"] * 3 + [None] + ["Sentinel-1C", "Sentinel-1A"] + ["Sentinel-1D"] * 2
    write_extracted(
        tmp_path,
        Month(2026, 3),
        with_satellites(dots, satellites),
        {
            single: shapely.box(-52.0, 49.5, -48.0, 51.0),
            first: shapely.box(-52.0, 50.0, -48.0, 51.0),
            second: shapely.box(-52.0, 49.0, -48.0, 50.0),
        },
        [("202603010900", "202603080930"), ("202603080900", "202603160930")],
    )
    targets = fixed_targets(tmp_path)
    build(tmp_path, targets)

    split = split_by_satellite(read_inputs(tmp_path, targets))

    table = pq.read_table(table_path(tmp_path, Variant.ALL_DETECTIONS)).to_pandas()
    by_cell_week = split.dots.groupby(["iso_year", "iso_week", "row", "col"]).size()
    keys = zip(
        table["iso_year"],
        table["iso_week"],
        cell_row(table["cell_lat"].to_numpy()),
        cell_col(table["cell_lon"].to_numpy()),
        strict=True,
    )
    assert [int(by_cell_week.get(key, 0)) for key in keys] == table["dots"].tolist()
    assert table["dots"].sum() == 6
    assert split.dots["satellite"].value_counts().to_dict() == {
        "Sentinel-1C": 3,
        "Sentinel-1D": 2,
        "Sentinel-1A": 1,
    }


def test_a_table_whose_dots_differ_from_the_detections_split_by_satellite_is_refused(tmp_path):
    imaged = at("2026-03-04 09:30")
    write_extracted(
        tmp_path,
        Month(2026, 3),
        with_satellites([Dot(imaged, *moved(*CELL, north_m=9_000, east_m=9_000))], ["S1"]),
        {imaged: shapely.box(-51.0, 49.5, -49.0, 51.0)},
        [("202603010900", "202603090930")],
    )
    targets = fixed_targets(tmp_path)
    build(tmp_path, targets)
    split = split_by_satellite(read_inputs(tmp_path, targets))
    table = read_table(table_path(tmp_path, Variant.ALL_DETECTIONS))
    assert table["dots"].sum() == 1
    check_split(table, split.dots)

    stale = table.assign(dots=table["dots"] * 2)

    with pytest.raises(SatelliteError):
        check_split(stale, split.dots)


# The made-up world of the command's run: every week of February and March of 2020 to 2026,
# each region cell holds 0 to 3 bergs. Each pass images the whole fetch box. Before 2025 one
# satellite images each week. In 2025, Sentinel-1A and Sentinel-1C each image every week and
# see the same bergs; in 2026, Sentinel-1C and Sentinel-1D do, and Sentinel-1D reports each berg
# twice over, as two dots apart.
WORLD_YEARS = range(2020, 2027)
SATELLITES = {
    **{year: (("Sentinel-1", 1),) for year in range(2020, 2024)},
    2024: (("Sentinel-1A", 1),),
    2025: (("Sentinel-1A", 1), ("Sentinel-1C", 1)),
    2026: (("Sentinel-1C", 1), ("Sentinel-1D", 2)),
}


def weeks_of(year: int) -> list[Week]:
    week = Week.of(at(f"{year}-02-01 00:00"))
    if week.start.month == 1:
        week = week.plus(1)
    weeks = []
    while week.end <= at(f"{year}-03-31 09:00"):
        weeks.append(week)
        week = week.plus(1)
    return weeks


def pass_detections(
    random: np.random.Generator, imaged: datetime, counts: np.ndarray, satellite: str
) -> pd.DataFrame:
    """One pass's dots, at most six per cell, each in its own sixth of the cell, so no two lie
    within 200 m."""
    rows, cols, slots = [], [], []
    for row, col, count in zip(REGION_ROWS, REGION_COLS, counts, strict=True):
        rows += [row] * count
        cols += [col] * count
        slots += list(range(count))
    slot = np.array(slots, dtype=int)
    lat = cell_south(np.array(rows)) + (slot // 2 + random.uniform(0.1, 0.9, len(slot))) * (
        CELL_HEIGHT_DEG / 3
    )
    lon = cell_west(np.array(cols)) + (slot % 2 + random.uniform(0.1, 0.9, len(slot))) * (
        CELL_WIDTH_DEG / 2
    )
    n = len(slot)
    return pd.DataFrame(
        {
            "observed_at": [pd.Timestamp(imaged)] * n,
            "lat": lat,
            "lon": lon,
            "length_m": 90.0,
            "area_m2": 5000.0,
            "sig_hh": 150.0,
            "sig_hv": 120.0,
            "ib_score": 200.0,
            "icedist_km": 50.0,
            "ais_km": np.nan,
            "sat": satellite,
        }
    )[DETECTIONS_SCHEMA.names]


def run_step(step: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", f"iceberg_forecast.{step}", *args], cwd=ML_DIR, check=True
    )


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    out = tmp_path_factory.mktemp("satellites")
    random = np.random.default_rng(2026)
    berg_counts = {}
    for year in WORLD_YEARS:
        by_month: dict[int, tuple[list, dict]] = {2: ([], {}), 3: ([], {})}
        for week in weeks_of(year):
            counts = random.choice([0, 0, 0, 1, 2, 3], size=len(REGION_ROWS))
            berg_counts[week] = counts
            for day, (satellite, dots_per_berg) in enumerate(SATELLITES[year]):
                imaged = week.start + timedelta(days=2 + 2 * day, hours=12)
                found, frames = by_month[imaged.month]
                found.append(pass_detections(random, imaged, counts * dots_per_berg, satellite))
                frames[imaged] = FETCH_BOX.polygon
        for month, (found, frames) in by_month.items():
            write_extracted(
                out,
                Month(year, month),
                pd.concat(found, ignore_index=True),
                frames,
                [(f"{year}01250900", f"{year}02280900")]
                if month == 2
                else [(f"{year}02280900", f"{year}03310900")],
            )
    targets = fixed_targets(out)
    run_step("table", "--out", str(out), "--fixed-targets", str(targets))
    run_step("train", "--data", str(out), "--out", str(out))
    return out, targets, berg_counts


def test_the_command_recovers_a_satellite_that_reports_twice_the_dots_of_sentinel_1c(world):
    out, targets, _ = world
    result_path = out / "satellite_sensitivity.json"

    run_step(
        "satellites",
        "--data",
        str(out),
        "--fixed-targets",
        str(targets),
        "--metrics",
        str(out / "metrics.json"),
        "--json",
        str(result_path),
    )

    result = json.loads(result_path.read_text())
    measured = result["years"]["2026"]["ratios"]["Sentinel-1D"]
    assert (measured["ratio"], measured["interval_95"]) == (2.0, [2.0, 2.0])
    assert measured["pairs"] == len(REGION_ROWS) * len(weeks_of(2026))
    # Two satellites that see the same bergs measure a ratio of 1.
    assert result["years"]["2025"]["ratios"]["Sentinel-1A"]["ratio"] == 1.0
    assert result["rescored"]["divisors"] == {"Sentinel-1C": 1.0, "Sentinel-1D": 2.0}
    assert "after 2026 was scored" in result["note"]


def test_rescaling_by_the_measured_ratio_gives_back_the_rates_of_sentinel_1c(world):
    out, targets, berg_counts = world
    table = read_table(table_path(out, Variant.ALL_DETECTIONS))
    split = split_by_satellite(read_inputs(out, targets))

    scaled = rescaled(table, split.dots, {"Sentinel-1D": 2.0}, 2026)

    rows = scaled[scaled["iso_year"] == 2026].sort_values(["iso_week", "cell_lat", "cell_lon"])
    region_order = np.lexsort((cell_west(REGION_COLS), cell_south(REGION_ROWS)))
    expected = np.concatenate([berg_counts[week][region_order] for week in weeks_of(2026)]).astype(
        float
    )
    assert rows["rate"].tolist() == expected.tolist()
    # The table itself counts both satellites: 1 + 2 dots per berg over two full looks.
    unscaled = table[table["iso_year"] == 2026].sort_values(["iso_week", "cell_lat", "cell_lon"])
    assert unscaled["rate"].tolist() == (expected * 1.5).tolist()
    # Other years are not touched.
    before = table["iso_year"] < 2026
    assert scaled.loc[before, "rate"].equals(table.loc[before, "rate"])


def test_rescaling_every_satellite_by_1_leaves_every_score_unchanged(world):
    out, targets, _ = world
    table = read_table(table_path(out, Variant.ALL_DETECTIONS))
    split = split_by_satellite(read_inputs(out, targets))

    unchanged = rescore(
        table, rescaled(table, split.dots, {"Sentinel-1C": 1.0, "Sentinel-1D": 1.0}, 2026), 2026
    )
    halved = rescore(table, rescaled(table, split.dots, {"Sentinel-1D": 2.0}, 2026), 2026)

    assert unchanged["rescaled"] == unchanged["unscaled"]
    assert (
        halved["rescaled"]["all_rows"]["persistence"]
        != halved["unscaled"]["all_rows"]["persistence"]
    )


def test_the_command_stops_when_the_unscaled_rerun_does_not_reproduce_metrics_json(world, tmp_path):
    out, targets, _ = world
    metrics = json.loads((out / "metrics.json").read_text())
    metrics["runs"]["main"]["scores"]["all_rows"]["persistence"]["rmse"] += 0.0001
    doctored = tmp_path / "metrics.json"
    doctored.write_text(json.dumps(metrics))

    with pytest.raises(SatelliteError, match="does not reproduce"):
        run(out, targets, doctored)
