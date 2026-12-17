import shutil
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from mosaics import REAL_2026, Detection, write_mosaic

from iceberg_forecast.fetch import (
    FetchError,
    Login,
    Month,
    fetch_month,
    month_files,
    months_in,
    parse_args,
)
from iceberg_forecast.raw import MosaicFormatError

APRIL = Month(2026, 4)


class FakeServer:
    """Stands in for Copernicus Marine: copies the given zips into the download folder."""

    def __init__(self, *zips: Path) -> None:
        self.zips = zips
        self.folders: list[Path] = []

    def __call__(self, month: Month, into: Path) -> list[Path]:
        self.folders.append(into)
        return [Path(shutil.copy(path, into)) for path in self.zips]


def test_writes_the_month_then_done_and_deletes_the_zips(tmp_path):
    server = FakeServer(REAL_2026)

    fetch_month(APRIL, tmp_path, server)

    files = month_files(tmp_path, APRIL)
    detections = pq.read_table(files.detections)
    assert detections.column_names == [
        "observed_at",
        "lat",
        "lon",
        "length_m",
        "area_m2",
        "sig_hh",
        "sig_hv",
        "ib_score",
        "icedist_km",
        "ais_km",
        "sat",
    ]
    assert detections.num_rows == 22
    assert detections.column("ais_km").null_count == 10
    frames = pq.read_table(files.frames)
    assert frames.column_names == ["frame_time", "geometry"]
    assert frames.column("frame_time").to_pylist() == [datetime(2026, 4, 25, 9, 17, 17, tzinfo=UTC)]
    assert files.done.read_text() == f"{REAL_2026.name}\n"
    assert not server.folders[0].exists()


def test_month_with_a_done_file_is_skipped(tmp_path):
    fetch_month(APRIL, tmp_path, FakeServer(REAL_2026))
    second_run = FakeServer(REAL_2026)

    fetch_month(APRIL, tmp_path, second_run)

    assert second_run.folders == []


def test_failed_month_leaves_no_done_and_is_fetched_again(tmp_path):
    broken = write_mosaic(
        tmp_path,
        "202604180922-202604250917",
        [Detection("2026-04-25 09:17:17", 50.0, -50.0)],
        [],
        without_field="lat",
    )
    server = FakeServer(broken)

    with pytest.raises(MosaicFormatError):
        fetch_month(APRIL, tmp_path / "out", server)

    assert not month_files(tmp_path / "out", APRIL).done.exists()
    assert not server.folders[0].exists()

    fetch_month(APRIL, tmp_path / "out", FakeServer(REAL_2026))

    assert month_files(tmp_path / "out", APRIL).done.exists()


def test_month_without_files_on_the_server_is_an_error(tmp_path):
    with pytest.raises(FetchError):
        fetch_month(APRIL, tmp_path, FakeServer())

    assert list(tmp_path.iterdir()) == []


def test_login_is_not_in_its_repr():
    text = repr(Login(username="someone@example.com", password="hunter2"))

    assert "someone@example.com" not in text
    assert "hunter2" not in text


def test_years_and_months_are_inclusive_ranges():
    args = parse_args(["--years", "2020-2026", "--months", "2-8"])

    months = months_in(args.years, args.months)

    assert len(months) == 49
    assert (months[0], months[-1]) == (Month(2020, 2), Month(2026, 8))
