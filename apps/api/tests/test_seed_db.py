"""What the seed writes, and that it fails loudly and writes nothing when it cannot work."""
from __future__ import annotations

import argparse
import logging
import shutil
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest

from app.config import get_settings
from app.data import copernicus_fetcher
from app.data.copernicus_fetcher import CopernicusFetchError
from scripts import seed_db
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

FIXTURE = Path(__file__).parent / "fixtures" / (
    "iceberg_point_iw_mosaic_202604180922-202604250917.zip"
)
FIXTURE_ROWS = 29


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(seed_db, "configure_logging", lambda level: None)
    writes = {
        "icebergs_collection": Mock(),
        "observations_collection": Mock(),
        "ensure_indexes": AsyncMock(),
        "upsert_observations": AsyncMock(
            return_value={"observations_upserted": 0, "icebergs_upserted": 0}
        ),
        "count_icebergs": AsyncMock(return_value=0),
    }
    for name, mock in writes.items():
        monkeypatch.setattr(seed_db, name, mock)
    return writes


def _assert_nothing_written(db):
    for name, mock in db.items():
        assert not mock.called, f"{name} was called"


async def test_seed_exits_nonzero_and_writes_nothing_when_fetch_fails(
    db, environment, monkeypatch, caplog
):
    def fail(**_kwargs):
        raise CopernicusFetchError("source is down")

    monkeypatch.setattr(seed_db, "fetch_observations", fail)

    with caplog.at_level(logging.ERROR):
        code = await seed_db.seed(argparse.Namespace(wipe=True))

    assert code == 1
    assert "source is down" in caplog.text
    _assert_nothing_written(db)


async def test_seed_exits_nonzero_and_writes_nothing_when_fetch_is_empty(
    db, environment, monkeypatch
):
    monkeypatch.setattr(seed_db, "fetch_observations", lambda **_kwargs: pd.DataFrame())

    assert await seed_db.seed(argparse.Namespace(wipe=True)) == 1
    _assert_nothing_written(db)


@pytest.fixture()
def environment(monkeypatch, tmp_path):
    """Settings for one weekly scan and a land mask holding the island.

    The database address is one nothing listens on, so a write the mocks miss fails.
    """
    land = write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)])
    for name, value in {
        "MONGODB_URI": "mongodb://127.0.0.1:9",
        "COPERNICUSMARINE_SERVICE_USERNAME": "user",
        "COPERNICUSMARINE_SERVICE_PASSWORD": "secret",
        "ICEBERG_WEEKS": "1",
        "SHIP_FILTER_KM": "2.0",
        "LAND_MASK_PATH": str(land),
    }.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def copernicus(monkeypatch) -> list[str]:
    """Serve the real 2026-04-25 mosaic fixture for whichever week the seed asks for.

    Returns the names of the files it served.
    """
    served: list[str] = []

    def download(filter: str, out_dir: Path, username: str, password: str) -> list[Path]:
        served.append(FIXTURE.name)
        return [Path(shutil.copy(FIXTURE, out_dir / FIXTURE.name))]

    monkeypatch.setattr(copernicus_fetcher, "_download", download)
    return served


def _use_land_mask(monkeypatch, path: Path) -> None:
    monkeypatch.setenv("LAND_MASK_PATH", str(path))
    get_settings.cache_clear()


async def test_seed_drops_a_detection_on_an_island(db, environment, copernicus):
    assert await seed_db.seed(argparse.Namespace(wipe=False)) == 0

    (observations,) = db["upsert_observations"].call_args.args
    names = {obs.iceberg_name for obs in observations}
    assert ISLAND_DETECTION not in names
    assert len(names) == FIXTURE_ROWS - 2  # the ship and the island


async def test_seed_exits_nonzero_before_downloading_when_the_land_mask_is_missing(
    db, environment, copernicus, monkeypatch, tmp_path, caplog
):
    _use_land_mask(monkeypatch, tmp_path / "missing.parquet")

    with caplog.at_level(logging.ERROR):
        code = await seed_db.seed(argparse.Namespace(wipe=True))

    assert code == 1
    assert "missing.parquet" in caplog.text
    assert copernicus == []
    _assert_nothing_written(db)


async def test_seed_exits_nonzero_and_writes_nothing_when_a_detection_is_outside_the_land_mask(
    db, environment, copernicus, monkeypatch, tmp_path
):
    _use_land_mask(monkeypatch, write_mask(tmp_path / "arctic.parquet", [], lat_min=60.0))

    assert await seed_db.seed(argparse.Namespace(wipe=True)) == 1
    _assert_nothing_written(db)
