"""The years the forecast may learn from, and the product change that splits them into two
eras."""

from __future__ import annotations

from datetime import UTC, datetime

# The years before 2026, which is scored once, at the end of the improvement round: the fixed
# spots of rule F3 are found from these years only, and the fold harness reads no later year.
KNOWN_YEARS = (2020, 2021, 2022, 2023, 2024, 2025)

# From 30 November 2023 the Copernicus detection system removes ships with AIS tracks and
# sea-ice floes near the ice edge, and reports finer lengths, so counts before and after it are
# not the same quantity.
DETECTOR_CHANGE = datetime(2023, 11, 30, tzinfo=UTC)
