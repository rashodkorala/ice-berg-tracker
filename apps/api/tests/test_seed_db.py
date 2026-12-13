"""What the seed writes, and that it fails loudly and writes nothing when it cannot work."""
from __future__ import annotations

import argparse
import logging
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest

from app.config import get_settings
from app.data import copernicus_fetcher
from app.data.copernicus_fetcher import CopernicusFetchError, FetchResult
from scripts import seed_db
from tests.land import ISLAND_DETECTION, ISLAND_LAT, ISLAND_LON, square, write_mask

FIXTURES = Path(__file__).parent / "fixtures"
# Each feed's real 2026-04-25 mosaic fixture, by dataset id.
FIXTURE_BY_DATASET = {
    "cmems_sat-si_arc_berg-point_nrt_iw_d": FIXTURES
    / "iceberg_point_iw_mosaic_202604180922-202604250917.zip",
    "cmems_sat-si_arc_berg-point_nrt_ew_d": FIXTURES
    / "iceberg_point_ew_mosaic_202604210444-202604250415.zip",
    "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr": FIXTURES
    / "iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
}
# Rows each fixture keeps: the IW one also holds a ship and the island.
KEPT = {"iw": 29 - 2, "ew": 6, "rcm": 6}


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(seed_db, "configure_logging", lambda level: None)
    writes = {
        "observations_collection": Mock(),
        "ensure_indexes": AsyncMock(),
        "upsert_observations": AsyncMock(return_value=0),
        "count_observations": AsyncMock(return_value=0),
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
    monkeypatch.setattr(
        seed_db,
        "fetch_observations",
        lambda **_kwargs: FetchResult(observations=pd.DataFrame(), missing_feeds=()),
    )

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


@dataclass
class FakeCopernicus:
    # What it serves for whichever week the seed asks for, by dataset id. A dataset left
    # out has no file for any week.
    fixtures: dict[str, Path]
    served: list[str] = field(default_factory=list)


@pytest.fixture()
def copernicus(monkeypatch) -> FakeCopernicus:
    """Serve each feed's real 2026-04-25 mosaic fixture for whichever week the seed asks for."""
    fake = FakeCopernicus(fixtures=dict(FIXTURE_BY_DATASET))

    def download(
        dataset_id: str, filter: str, out_dir: Path, username: str, password: str
    ) -> list[Path]:
        fixture = fake.fixtures.get(dataset_id)
        if fixture is None:
            return []
        fake.served.append(fixture.name)
        return [Path(shutil.copy(fixture, out_dir / fixture.name))]

    monkeypatch.setattr(copernicus_fetcher, "_download", download)
    return fake


def _use_land_mask(monkeypatch, path: Path) -> None:
    monkeypatch.setenv("LAND_MASK_PATH", str(path))
    get_settings.cache_clear()


def _written_per_feed(db) -> dict[str, int]:
    (observations,) = db["upsert_observations"].call_args.args
    return dict(Counter(obs.feed for obs in observations))


async def test_seed_writes_every_feed_and_drops_a_detection_on_an_island(
    db, environment, copernicus
):
    assert await seed_db.seed(argparse.Namespace(wipe=False)) == 0

    (observations,) = db["upsert_observations"].call_args.args
    assert ISLAND_DETECTION not in {obs.iceberg_name for obs in observations}
    assert _written_per_feed(db) == KEPT


async def test_seed_writes_the_other_feeds_then_exits_nonzero_when_one_feed_has_no_file(
    db, environment, copernicus, caplog
):
    del copernicus.fixtures["cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr"]

    with caplog.at_level(logging.ERROR):
        code = await seed_db.seed(argparse.Namespace(wipe=False))

    assert code == 1
    assert _written_per_feed(db) == {"iw": KEPT["iw"], "ew": KEPT["ew"]}
    assert "RADARSAT Constellation" in caplog.text
    assert "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr" in caplog.text


async def test_seed_exits_nonzero_before_downloading_when_the_land_mask_is_missing(
    db, environment, copernicus, monkeypatch, tmp_path, caplog
):
    _use_land_mask(monkeypatch, tmp_path / "missing.parquet")

    with caplog.at_level(logging.ERROR):
        code = await seed_db.seed(argparse.Namespace(wipe=True))

    assert code == 1
    assert "missing.parquet" in caplog.text
    assert copernicus.served == []
    _assert_nothing_written(db)


async def test_seed_exits_nonzero_and_writes_nothing_when_a_detection_is_outside_the_land_mask(
    db, environment, copernicus, monkeypatch, tmp_path
):
    _use_land_mask(monkeypatch, write_mask(tmp_path / "arctic.parquet", [], lat_min=60.0))

    assert await seed_db.seed(argparse.Namespace(wipe=True)) == 1
    _assert_nothing_written(db)
