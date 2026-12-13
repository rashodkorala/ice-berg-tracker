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


async def test_seed_exits_nonzero_and_writes_nothing_when_fetch_fails(db, monkeypatch, caplog):
    def fail(**_kwargs):
        raise CopernicusFetchError("source is down")

    monkeypatch.setattr(seed_db, "fetch_observations", fail)

    with caplog.at_level(logging.ERROR):
        code = await seed_db.seed(argparse.Namespace(wipe=True))

    assert code == 1
    assert "source is down" in caplog.text
    _assert_nothing_written(db)


async def test_seed_exits_nonzero_and_writes_nothing_when_fetch_is_empty(db, monkeypatch):
    monkeypatch.setattr(seed_db, "fetch_observations", lambda **_kwargs: pd.DataFrame())

    assert await seed_db.seed(argparse.Namespace(wipe=True)) == 1
    _assert_nothing_written(db)


@pytest.fixture()
def environment(monkeypatch, tmp_path):
    """Settings for one weekly scan, with a database address nothing listens on."""
    for name, value in {
        "MONGODB_URI": "mongodb://127.0.0.1:9",
        "COPERNICUSMARINE_SERVICE_USERNAME": "user",
        "COPERNICUSMARINE_SERVICE_PASSWORD": "secret",
        "ICEBERG_WEEKS": "1",
        "SHIP_FILTER_KM": "2.0",
    }.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def copernicus(monkeypatch):
    """Serve the real 2026-04-25 mosaic fixture for whichever week the seed asks for."""

    def download(filter: str, out_dir: Path, username: str, password: str) -> list[Path]:
        return [Path(shutil.copy(FIXTURE, out_dir / FIXTURE.name))]

    monkeypatch.setattr(copernicus_fetcher, "_download", download)


async def test_seed_drops_a_detection_on_an_island(
    db, environment, copernicus, monkeypatch, tmp_path
):
    land = write_mask(tmp_path / "land.parquet", [square(ISLAND_LAT, ISLAND_LON)])
    monkeypatch.setenv("LAND_MASK_PATH", str(land))
    get_settings.cache_clear()

    assert await seed_db.seed(argparse.Namespace(wipe=False)) == 0

    (observations,) = db["upsert_observations"].call_args.args
    names = {obs.iceberg_name for obs in observations}
    assert ISLAND_DETECTION not in names
    assert len(names) == FIXTURE_ROWS - 2  # the ship and the island
