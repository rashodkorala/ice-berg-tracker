"""The fixed target rule, the test the seed and the cleanup share, and the list file."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from app.config import API_ROOT
from app.data.fixed_targets import (
    CURRENT_PARAMETERS,
    FixedTarget,
    FixedTargetList,
    FixedTargetsError,
    find_fixed_targets,
)
from tests.fixed import A_YEAR_OF_DAYS, detections_around, moved, target, write_targets

# In Notre Dame Bay, Newfoundland, and off Svalbard, where a degree of longitude is a third
# as long.
ROCK = (49.9, -55.4)
SVALBARD_ROCK = (78.2, 15.4)


def _find(*groups: list[tuple[float, float, datetime]]) -> list[FixedTarget]:
    detections = [detection for group in groups for detection in group]
    return find_fixed_targets(
        [lat for lat, _, _ in detections],
        [lon for _, lon, _ in detections],
        np.array(
            [seen.astimezone(UTC).replace(tzinfo=None) for _, _, seen in detections],
            dtype="datetime64[s]",
        ),
    )


def _positions(targets: list[FixedTarget]) -> list[tuple[float, float]]:
    return [(t.latitude, t.longitude) for t in targets]


def test_lists_a_tight_site_seen_on_12_days_over_300():
    [listed] = _find(detections_around(*ROCK, days=A_YEAR_OF_DAYS))

    assert (listed.latitude, listed.longitude) == pytest.approx(ROCK, abs=1e-5)
    assert listed.days_seen == 12
    assert listed.detections == 12
    assert listed.first_seen == date(2026, 1, 5)
    assert listed.last_seen == date(2026, 1, 5) + timedelta(days=300)
    assert listed.spread_m == pytest.approx(20, abs=0.5)


@pytest.mark.parametrize(
    ("span_days", "listed"), [(300, True), (180, True), (179, False), (120, False)]
)
def test_lists_a_site_only_when_its_first_and_last_detections_are_180_days_apart(
    span_days, listed
):
    days = [round(span_days * k / 11) for k in range(12)]

    assert len(_find(detections_around(*ROCK, days=days))) == listed


@pytest.mark.parametrize(("dates", "listed"), [(12, True), (10, True), (9, False)])
def test_lists_a_site_only_when_it_is_seen_on_10_distinct_dates(dates, listed):
    # Twelve detections each time; with fewer dates, some dates have two.
    on = [round(300 * k / (dates - 1)) for k in range(dates)]
    days = [on[k % dates] for k in range(12)]

    assert len(_find(detections_around(*ROCK, days=days))) == listed


@pytest.mark.parametrize(("spread_m", "listed"), [(20, True), (40, True), (60, False)])
def test_lists_a_site_only_when_its_detections_spread_45_m_or_less(spread_m, listed):
    assert len(_find(detections_around(*ROCK, days=A_YEAR_OF_DAYS, radius_m=spread_m))) == listed


@pytest.mark.parametrize(("passing", "listed"), [(60, True), (70, False)])
def test_skips_a_tight_site_that_is_under_15_percent_of_the_detections_within_1_km(
    passing, listed
):
    # The site's 12 detections are 12/72 = 17% or 12/82 = 15% of what is within 1 km.
    rock = detections_around(*ROCK, days=A_YEAR_OF_DAYS)
    crowd = detections_around(*ROCK, days=[100] * passing, radius_m=500)

    assert _positions(_find(rock, crowd)) == ([pytest.approx(ROCK, abs=1e-5)] if listed else [])


@pytest.mark.parametrize("apart_m", [200, 300])
def test_lists_two_rocks_a_few_hundred_metres_apart_as_two_targets(apart_m):
    west = SVALBARD_ROCK
    east = moved(*west, east_m=apart_m)

    found = _find(
        detections_around(*west, days=A_YEAR_OF_DAYS),
        detections_around(*east, days=A_YEAR_OF_DAYS),
    )

    assert _positions(found) == [pytest.approx(west, abs=1e-5), pytest.approx(east, abs=1e-5)]


TARGETS = FixedTargetList(
    parameters=CURRENT_PARAMETERS, targets=(target(*ROCK), target(*SVALBARD_ROCK))
)


@pytest.mark.parametrize("rock", [ROCK, SVALBARD_ROCK], ids=["50N", "78N"])
@pytest.mark.parametrize(
    ("north_m", "east_m", "near"),
    [
        (100, 0, True),
        (-100, 0, True),
        (0, 100, True),
        (0, -100, True),
        (200, 0, False),
        (-200, 0, False),
        (0, 200, False),
        (0, -200, False),
    ],
)
def test_flags_a_point_within_150_m_of_a_target(rock, north_m, east_m, near):
    lat, lon = moved(*rock, north_m=north_m, east_m=east_m)

    assert TARGETS.near_fixed_target([lat], [lon]).tolist() == [near]


def test_flags_points_anywhere_in_a_large_batch():
    far = moved(*ROCK, north_m=5_000)
    near = moved(*SVALBARD_ROCK, east_m=50)
    lat, lon = zip(*([far] * 10_000 + [near]), strict=True)

    flagged = TARGETS.near_fixed_target(lat, lon)

    assert np.flatnonzero(flagged).tolist() == [10_000]


def test_an_empty_list_flags_nothing():
    empty = FixedTargetList(parameters=CURRENT_PARAMETERS, targets=())

    assert empty.near_fixed_target([ROCK[0]], [ROCK[1]]).tolist() == [False]


def test_a_written_list_loads_back_the_same_with_one_target_per_line_in_order(tmp_path):
    path = write_targets(tmp_path / "fixed_targets.json", [target(*SVALBARD_ROCK), target(*ROCK)])

    loaded = FixedTargetList.load(path)

    assert loaded.targets == (target(*ROCK), target(*SVALBARD_ROCK))
    assert loaded.parameters == CURRENT_PARAMETERS
    rows = [line for line in path.read_text().splitlines() if '"latitude"' in line]
    assert [FixedTarget.model_validate_json(row.strip().rstrip(",")) for row in rows] == [
        target(*ROCK),
        target(*SVALBARD_ROCK),
    ]


VALID = {
    "format_version": 1,
    "parameters": CURRENT_PARAMETERS.model_dump(mode="json"),
    "targets": [target(*ROCK).model_dump(mode="json")],
}
VALID_TARGET = VALID["targets"][0]


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{not json",
        json.dumps({**VALID, "format_version": 2}),
        json.dumps({"format_version": 1, "targets": VALID["targets"]}),
        json.dumps({**VALID, "targets": [{**VALID_TARGET, "latitude": 95}]}),
        json.dumps({**VALID, "targets": [{**VALID_TARGET, "spread_m": None}]}),
        json.dumps({**VALID, "targets": [{**VALID_TARGET, "first_seen": "2026-12-01"}]}),
        json.dumps({**VALID, "targets": [{**VALID_TARGET, "colour": "grey"}]}),
    ],
    ids=[
        "empty",
        "not JSON",
        "another format version",
        "no parameters",
        "latitude out of range",
        "no spread",
        "first seen after last seen",
        "unknown field",
    ],
)
def test_a_malformed_list_raises(tmp_path, content):
    path = tmp_path / "fixed_targets.json"
    path.write_text(content)

    with pytest.raises(FixedTargetsError):
        FixedTargetList.load(path)


def test_a_missing_list_raises(tmp_path):
    with pytest.raises(FixedTargetsError):
        FixedTargetList.load(tmp_path / "missing.json")


def test_the_committed_list_loads():
    FixedTargetList.load(API_ROOT / "app" / "data" / "fixed_targets.json")
