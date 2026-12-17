import logging
import shutil
import traceback
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, quote_plus

import copernicusmarine
import pyarrow.parquet as pq
import pytest
from mosaics import PLANTED_2026, Detection, Frame, box_ring, write_mosaic

from iceberg_forecast.fetch import (
    PASSWORD_VAR,
    USERNAME_VAR,
    FetchError,
    Login,
    Month,
    NoFilesOnServer,
    download_month,
    fetch_month,
    fetch_months,
    find_login,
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
    server = FakeServer(PLANTED_2026)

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
    assert files.done.read_text() == f"{PLANTED_2026.name}\n"
    assert not server.folders[0].exists()


def test_the_months_log_line_counts_frames_left_out_as_their_rings_enclose_no_area(
    tmp_path, caplog
):
    # Two frames whose rings run out and back along one line, and one with area.
    collapsed = [(-50.0, 50.0), (-49.0, 50.5), (-49.5, 50.25), (-50.0, 50.0)]
    mosaic = write_mosaic(
        tmp_path,
        "202604180922-202604250917",
        [],
        [
            Frame("20260425_091717", [collapsed]),
            Frame("20260425_091742", [collapsed]),
            Frame("20260425_091807", [box_ring(-50.0, 51.0, -49.0, 52.0)]),
        ],
    )
    caplog.set_level(logging.INFO, logger="iceberg_forecast.fetch")

    fetch_month(APRIL, tmp_path / "out", FakeServer(mosaic))

    frames = pq.read_table(month_files(tmp_path / "out", APRIL).frames)
    assert frames.num_rows == 1
    (line,) = [
        record.getMessage() for record in caplog.records if "2026-04:" in record.getMessage()
    ]
    assert "1 frames, 2 frames left out as their rings enclose no area" in line


def test_month_with_a_done_file_is_skipped(tmp_path):
    fetch_month(APRIL, tmp_path, FakeServer(PLANTED_2026))
    second_run = FakeServer(PLANTED_2026)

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

    fetch_month(APRIL, tmp_path / "out", FakeServer(PLANTED_2026))

    assert month_files(tmp_path / "out", APRIL).done.exists()


def test_month_without_files_on_the_server_is_an_error(tmp_path):
    with pytest.raises(NoFilesOnServer):
        fetch_month(APRIL, tmp_path, FakeServer())

    assert list(tmp_path.iterdir()) == []


def test_a_run_goes_past_a_month_without_files_and_names_it(tmp_path):
    february, march = Month(2020, 2), Month(2020, 3)

    def server(month: Month, into: Path) -> list[Path]:
        return [] if month == february else FakeServer(PLANTED_2026)(month, into)

    without_files = fetch_months([february, march], tmp_path, server)

    assert without_files == [february]
    assert not month_files(tmp_path, february).done.exists()
    assert month_files(tmp_path, march).done.exists()


def test_a_run_stops_at_a_month_that_fails_otherwise(tmp_path):
    asked: list[Month] = []

    def server(month: Month, into: Path) -> list[Path]:
        asked.append(month)
        raise FetchError(f"{month}: download failed")

    with pytest.raises(FetchError):
        fetch_months([APRIL, Month(2026, 5)], tmp_path, server)

    assert asked == [APRIL]


def test_login_is_not_in_its_repr():
    text = repr(Login(username="someone@example.com", password="hunter2"))

    assert "someone@example.com" not in text
    assert "hunter2" not in text


def test_a_failed_download_shows_neither_part_of_the_login(tmp_path, monkeypatch):
    login = Login(username="someone@example.com", password="p@ss word/1")

    def failing_get(**kwargs):
        user, password = kwargs["username"], kwargs["password"]
        raise RuntimeError(
            f"401 for {user}:{password} at https://host/login?user={quote(user, safe='')}"
            f"&password={quote_plus(password)}"
        )

    monkeypatch.setattr(copernicusmarine, "get", failing_get)

    with pytest.raises(FetchError) as error:
        download_month(APRIL, tmp_path, login)

    shown = "".join(traceback.format_exception(error.value))
    assert "RuntimeError: 401 for" in str(error.value)
    for secret in (login.username, login.password):
        for form in (secret, quote(secret, safe=""), quote_plus(secret)):
            assert form not in shown


def test_years_and_months_are_inclusive_ranges():
    args = parse_args(["--years", "2020-2026", "--months", "2-8"])

    months = months_in(args.years, args.months)

    assert len(months) == 49
    assert (months[0], months[-1]) == (Month(2020, 2), Month(2026, 8))


def write_env_file(path: Path, username: str, password: str) -> Path:
    path.write_text(
        "# Copernicus Marine\n"
        "MONGODB_URI=mongodb+srv://user:pass@host/?retryWrites=true&w=majority\n"
        "this line is not an assignment\n"
        f"{USERNAME_VAR}={username}\n"
        f"{PASSWORD_VAR}='{password}'\n"
    )
    return path


def test_login_comes_from_the_environment_first(tmp_path):
    env_file = write_env_file(tmp_path / ".env", "file-user", "file-pass")

    login = find_login({USERNAME_VAR: "env-user", PASSWORD_VAR: "env-pass"}, env_file)

    assert (login.username, login.password) == ("env-user", "env-pass")


def test_login_comes_from_the_env_file_when_the_environment_lacks_it(tmp_path):
    env_file = write_env_file(tmp_path / ".env", "file-user", "p@ss=word")

    login = find_login({USERNAME_VAR: "env-user"}, env_file)

    # One source gives both parts, so the shell's username is not paired with the file's
    # password.
    assert (login.username, login.password) == ("file-user", "p@ss=word")


def test_missing_login_is_an_error_that_shows_no_value(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"{USERNAME_VAR}=only-the-user\n")

    with pytest.raises(FetchError) as error:
        find_login({PASSWORD_VAR: "only-the-pass"}, env_file)

    assert "only-the-user" not in str(error.value)
    assert "only-the-pass" not in str(error.value)
    with pytest.raises(FetchError):
        find_login({}, tmp_path / "absent.env")
