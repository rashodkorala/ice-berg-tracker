"""Iceberg source for the seed.

met.no removed its iceberg API, so no live source is wired in yet.
"""
from __future__ import annotations

import pandas as pd


class FetchError(RuntimeError):
    """Raised when the iceberg source cannot deliver observations."""


def fetch_observations() -> pd.DataFrame:
    raise FetchError("No iceberg source: met.no removed its iceberg API.")
