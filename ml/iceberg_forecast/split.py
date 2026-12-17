"""Which years train, pick settings and score (rule F7), and the product change that splits the
years into two eras."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

# From 30 November 2023 the Copernicus detection system removes ships with AIS tracks and
# sea-ice floes near the ice edge, and reports finer lengths, so counts before and after it are
# not the same quantity.
DETECTOR_CHANGE = datetime(2023, 11, 30, tzinfo=UTC)


@dataclass(frozen=True)
class Split:
    train_years: tuple[int, ...]
    select_year: int
    score_year: int

    @property
    def known_years(self) -> tuple[int, ...]:
        """The years before the scored one: the final model trains on them, and nothing
        computed from any other year reaches training or the choice of settings."""
        return (*self.train_years, self.select_year)


SPLIT = Split(train_years=(2020, 2021, 2022, 2023, 2024), select_year=2025, score_year=2026)
# The run on the years after the detector change only.
SPLIT_AFTER_CHANGE = Split(train_years=(2024,), select_year=2025, score_year=2026)
