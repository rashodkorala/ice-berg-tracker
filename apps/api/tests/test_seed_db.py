"""The seed fails loudly and writes nothing when the source has no data."""
from __future__ import annotations

import argparse
import logging
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest

from app.data.copernicus_fetcher import CopernicusFetchError
from scripts import seed_db


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(seed_db, "configure_logging", lambda level: None)
    writes = {
        "icebergs_collection": Mock(),
        "observations_collection": Mock(),
        "ensure_indexes": AsyncMock(),
        "upsert_observations": AsyncMock(),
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
