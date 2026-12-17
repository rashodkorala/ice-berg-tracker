"""Download Copernicus Sentinel-1 IW mosaics month by month and keep only the region.

    uv run --env-file ../.env python -m iceberg_forecast.fetch --years 2020-2026 --months 2-8

Each month's zips, about 500 MB in 2026, go to a temporary folder of their own and are
deleted once the month's detections and frames are written under `extracted/`. The `.done`
file is written last, so a month without one is fetched again and a month with one is
skipped. Each month has its own files, so several fetches can run at once on different
years.
"""

from __future__ import annotations

import argparse
import logging
import os
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import copernicusmarine
import pyarrow.parquet as pq

from iceberg_forecast.raw import MosaicFormatError, extract_month

logger = logging.getLogger(__name__)

DATASET_ID = "cmems_sat-si_arc_berg-point_nrt_iw_d"
FILE_PREFIX = "iceberg_point_iw_mosaic"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "forecast"
USERNAME_VAR = "COPERNICUSMARINE_SERVICE_USERNAME"
PASSWORD_VAR = "COPERNICUSMARINE_SERVICE_PASSWORD"


class FetchError(RuntimeError):
    """The login is missing, the download failed, or the server has no files for a month."""


@dataclass(frozen=True, order=True)
class Month:
    """A calendar month of files, which the server stores under `YYYY/MM/` of a file's
    window end."""

    year: int
    month: int

    @property
    def key(self) -> str:
        return f"{self.year}{self.month:02d}"

    def __str__(self) -> str:
        return f"{self.year}-{self.month:02d}"


@dataclass(frozen=True)
class MonthFiles:
    """Where one month's extract lives."""

    detections: Path
    frames: Path
    done: Path


def month_files(out_dir: Path, month: Month) -> MonthFiles:
    extracted = out_dir / "extracted"
    stem = f"iw_{month.key}"
    return MonthFiles(
        detections=extracted / f"{stem}_detections.parquet",
        frames=extracted / f"{stem}_frames.parquet",
        done=extracted / f"{stem}.done",
    )


@dataclass(frozen=True)
class Login:
    """A Copernicus Marine login. Neither part is in its repr, so no log line or traceback
    shows them."""

    username: str = field(repr=False)
    password: str = field(repr=False)


def login_from_env() -> Login:
    username = os.environ.get(USERNAME_VAR, "")
    password = os.environ.get(PASSWORD_VAR, "")
    if not username or not password:
        raise FetchError(f"Copernicus Marine login missing: set {USERNAME_VAR} and {PASSWORD_VAR}")
    return Login(username=username, password=password)


# Downloads one month's zips into a folder and returns their paths.
type Download = Callable[[Month, Path], list[Path]]


def download_month(month: Month, into: Path, login: Login) -> list[Path]:
    try:
        response = copernicusmarine.get(
            dataset_id=DATASET_ID,
            username=login.username,
            password=login.password,
            filter=f"*{month.year}/{month.month:02d}/{FILE_PREFIX}_*",
            output_directory=into,
            no_directories=True,
            disable_progress_bar=True,
        )
    # The toolbox raises plain exceptions of its own and of the HTTP and S3 clients under
    # it, with no common base, so any failure of this one call is a failed download.
    except Exception as exc:
        raise FetchError(
            f"{month}: download of {DATASET_ID} failed: {type(exc).__name__}: {exc}"
        ) from exc
    return [Path(file.file_path) for file in response.files]


def fetch_month(month: Month, out_dir: Path, download: Download) -> None:
    """Download, extract and write one month, unless its `.done` file exists.

    Raises `FetchError` when the server has no files for the month or the download fails,
    and `MosaicFormatError` when a file lacks a field the extract needs (rule F9). A month
    that fails leaves no `.done` file and no zips.
    """
    files = month_files(out_dir, month)
    if files.done.exists():
        logger.info("%s: skipped, already done", month)
        return

    with tempfile.TemporaryDirectory(prefix=f"iceberg_forecast_iw_{month.key}_") as tmp:
        started = time.monotonic()
        zips = download(month, Path(tmp))
        download_seconds = time.monotonic() - started
        if not zips:
            raise FetchError(f"{month}: the server has no {FILE_PREFIX} files for this month")
        download_mb = sum(path.stat().st_size for path in zips) / 1e6
        extract = extract_month(zips)
        names = sorted(path.name for path in zips)

    files.done.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(extract.detections, files.detections)
    pq.write_table(extract.frames, files.frames)
    files.done.write_text("".join(f"{name}\n" for name in names))
    logger.info(
        "%s: %d files, %.0f MB downloaded in %.0f s, %d detections, %d frames, %.0f s in all",
        month,
        len(names),
        download_mb,
        download_seconds,
        extract.detections.num_rows,
        extract.frames.num_rows,
        time.monotonic() - started,
    )


def months_in(years: range, months: range) -> list[Month]:
    return [Month(year, month) for year in years for month in months]


def _inclusive_range(text: str, low: int, high: int) -> range:
    """`2020-2026` or `2020` as a range, each end between `low` and `high`."""
    first, _, last = text.partition("-")
    try:
        start, stop = int(first), int(last or first)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not N or N-M") from None
    if not low <= start <= stop <= high:
        raise argparse.ArgumentTypeError(f"{text!r} must lie within {low}-{high}, low end first")
    return range(start, stop + 1)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--years",
        required=True,
        # Sentinel-1A launched in 2014.
        type=partial(_inclusive_range, low=2014, high=9999),
        help="a year or an inclusive range, such as 2020-2026",
    )
    parser.add_argument(
        "--months",
        required=True,
        type=partial(_inclusive_range, low=1, high=12),
        help="a month or an inclusive range, such as 2-8",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="default: ml/data/forecast")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("copernicusmarine").setLevel(logging.WARNING)
    # Copernicus writes the outer ring of many frames counter-clockwise. pyshp reads such a
    # ring as an outer ring, which is right, and warns about each one.
    logging.getLogger("shapefile").setLevel(logging.ERROR)
    try:
        download = partial(download_month, login=login_from_env())
        # Stop at the first month that fails; a rerun skips the months already done.
        for month in months_in(args.years, args.months):
            fetch_month(month, args.out, download)
    except (FetchError, MosaicFormatError) as exc:
        raise SystemExit(f"fetch stopped: {exc}") from exc


if __name__ == "__main__":
    main()
