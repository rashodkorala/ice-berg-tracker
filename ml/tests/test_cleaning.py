from datetime import UTC, datetime, timedelta

from forecast_data import Dot, detections, frames_with_passes, moved

from iceberg_forecast.sources import FIXED_TARGETS_PATH, FixedTarget, read_fixed_targets
from iceberg_forecast.table import Dropped, Variant, clean_detections, counted_detections

SPOT = (50.0, -50.0)
ALL_YEARS = range(2020, 2026)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def dropped_by(dots: list[Dot], spot_years=ALL_YEARS, targets=(), frames=None) -> list:
    """Why each detection is not counted, None for those that are."""
    clean = clean_detections(
        detections(dots),
        frames if frames is not None else frames_with_passes(dot.observed_at for dot in dots),
        list(targets),
        spot_years,
    )
    return (
        clean.detections["dropped"]
        .astype(object)
        .where(clean.detections["dropped"].notna(), None)
        .tolist()
    )


def test_F1_ships_are_dropped_and_detections_without_ship_distance_are_kept():
    when = at("2024-05-01 09:00")
    dots = [
        Dot(when, *moved(*SPOT, north_m=0), ais_km=1.99),
        Dot(when, *moved(*SPOT, north_m=5_000), ais_km=2.0),
        Dot(when, *moved(*SPOT, north_m=10_000), ais_km=None),
    ]

    assert dropped_by(dots) == [Dropped.SHIP, None, None]


def test_F2_detections_of_one_pass_within_200_m_are_one_detection():
    when = at("2024-05-01 09:00")
    later_frame = when + timedelta(seconds=25)
    frames = frames_with_passes([when, later_frame])
    # Both frames belong to one pass.
    frames["pass_start"] = frames["frame_time"].min()
    dots = [
        Dot(when, *SPOT),
        Dot(later_frame, *moved(*SPOT, east_m=190)),
        # A chain: each within 200 m of the one before, 380 m from the first.
        Dot(when, *moved(*SPOT, north_m=5_000)),
        Dot(when, *moved(*SPOT, north_m=5_190)),
        Dot(when, *moved(*SPOT, north_m=5_380)),
        Dot(when, *moved(*SPOT, north_m=10_000)),
        Dot(when, *moved(*SPOT, north_m=10_210)),
    ]

    assert dropped_by(dots, frames=frames) == [
        None,
        Dropped.SAME_BERG,
        None,
        Dropped.SAME_BERG,
        Dropped.SAME_BERG,
        None,
        None,
    ]


def test_F2_detections_of_different_passes_are_kept_however_close():
    dots = [
        Dot(at("2024-05-01 09:00"), *SPOT),
        Dot(at("2024-05-01 21:00"), *moved(*SPOT, east_m=50)),
    ]

    assert dropped_by(dots) == [None, None]


def test_F3_a_spot_seen_on_4_dates_in_2_years_is_fixed_and_all_its_detections_are_dropped():
    dots = [
        Dot(at("2021-04-01 09:00"), *SPOT),
        Dot(at("2021-04-09 09:00"), *moved(*SPOT, east_m=40)),
        Dot(at("2022-05-01 09:00"), *moved(*SPOT, north_m=-40)),
        Dot(at("2022-05-20 09:00"), *moved(*SPOT, north_m=60)),
        # Within 100 m of the spot in a year no spot is found from.
        Dot(at("2026-05-01 09:00"), *moved(*SPOT, east_m=-90)),
        Dot(at("2021-04-01 09:00"), *moved(*SPOT, east_m=400)),
    ]

    assert dropped_by(dots) == [Dropped.FIXED_SPOT] * 5 + [None]


def test_F3_three_dates_or_one_year_is_not_a_fixed_spot():
    three_dates = [
        Dot(at("2021-04-01 09:00"), *SPOT),
        Dot(at("2021-04-09 09:00"), *moved(*SPOT, east_m=40)),
        Dot(at("2022-05-01 09:00"), *moved(*SPOT, north_m=-40)),
    ]
    # A berg grounded on one spot for a season.
    one_year = [
        Dot(at(f"2023-05-{day:02d} 09:00"), *moved(*SPOT, north_m=20_000)) for day in (1, 5, 9, 13)
    ]

    assert dropped_by(three_dates + one_year) == [None] * 7


def test_F3_and_F7_the_score_year_cannot_make_a_spot_fixed():
    dots = [
        Dot(at("2025-04-01 09:00"), *SPOT),
        Dot(at("2025-04-09 09:00"), *moved(*SPOT, east_m=40)),
        Dot(at("2026-05-01 09:00"), *moved(*SPOT, north_m=-40)),
        Dot(at("2026-05-20 09:00"), *moved(*SPOT, north_m=60)),
    ]

    assert dropped_by(dots, spot_years=range(2020, 2026)) == [None] * 4
    assert dropped_by(dots, spot_years=range(2020, 2027)) == [Dropped.FIXED_SPOT] * 4


def test_F4_detections_within_150_m_of_a_listed_fixed_target_are_dropped():
    when = at("2024-05-01 09:00")
    dots = [
        Dot(when, *moved(*SPOT, east_m=145)),
        Dot(when, *moved(*SPOT, north_m=155)),
        Dot(when, *moved(*SPOT, north_m=-5_000)),
    ]

    assert dropped_by(dots, targets=[FixedTarget(*SPOT)]) == [Dropped.FIXED_TARGET, None, None]


def test_F4_reads_the_api_fixed_target_list():
    targets = read_fixed_targets(FIXED_TARGETS_PATH)

    assert len(targets) > 0
    assert FixedTarget(lat=49.66454, lon=-54.69055) in targets


def test_detection_without_a_frame_is_not_counted():
    when = at("2024-05-01 09:00")
    dots = [Dot(when, *SPOT), Dot(when + timedelta(hours=1), *moved(*SPOT, north_m=5_000))]

    assert dropped_by(dots, frames=frames_with_passes([when])) == [None, Dropped.NO_FRAME]


def test_ice_edge_variant_drops_detections_10_km_or_less_from_the_ice_edge():
    when = at("2024-05-01 09:00")
    dots = [
        Dot(when, *moved(*SPOT, north_m=0), icedist_km=10.0),
        Dot(when, *moved(*SPOT, north_m=5_000), icedist_km=10.5),
        Dot(when, *moved(*SPOT, north_m=10_000), icedist_km=None),
    ]
    clean = clean_detections(detections(dots), frames_with_passes([when]), [], ALL_YEARS)

    assert len(counted_detections(clean, Variant.ALL_DETECTIONS)) == 3
    kept = counted_detections(clean, Variant.NO_ICE_EDGE)["icedist_km"].tolist()
    assert kept[0] == 10.5
    assert len(kept) == 2
