from datetime import UTC, datetime

import pandas as pd
import pytest
import shapely
from mosaics import PLANTED_2026, REAL_2020, Detection, Frame, box_ring, write_mosaic

from iceberg_forecast.raw import MosaicFormatError, extract_month, read_mosaic

DETECTION_COLUMNS = [
    "observed_at",
    "lat",
    "lon",
    "length_m",
    "area_m2",
    "sig_hh",
    "sig_hv",
    "ib_score",
    "icedist_km",
    "ais_km",
    "sat",
]


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def test_reads_a_2026_mosaic():
    mosaic = read_mosaic(PLANTED_2026)

    detections = mosaic.detections
    assert list(detections.columns) == DETECTION_COLUMNS
    # The fixture's 29 records include 7 off West Greenland, north of 61N.
    assert len(detections) == 22
    assert detections["lat"].max() < 61
    first = detections[detections["lat"] == 47.947049429937145].iloc[0].to_dict()
    assert first == {
        "observed_at": pd.Timestamp("2026-04-25 09:17:17", tz="UTC"),
        "lat": 47.947049429937145,
        "lon": -47.440977130978645,
        "length_m": 56.71322938869296,
        "area_m2": 1978.46958190137,
        "sig_hh": 140.17438336001877,
        "sig_hv": 121.70249289914379,
        "ib_score": 206.7291963655661,
        "icedist_km": 222.5979368964038,
        "ais_km": 122.7373502165603,
        "sat": "Sentinel-1A",
    }
    # ais_chk is "NA" on 10 of them, which is no AIS data, not a distance.
    assert detections["ais_km"].isna().sum() == 10
    # The 1.5 km is planted, not real: the API's cutter copied a real detection and set its
    # ais_chk to "1.5", as no real detection in the source file is within 2 km of a ship.
    assert sorted(detections["ais_km"].dropna())[0] == 1.5

    # The one frame is planted too: a triangle the cutter drew, under the time of a real frame.
    assert list(mosaic.frames) == [utc("2026-04-25 09:17:17")]
    assert mosaic.frames[utc("2026-04-25 09:17:17")].area == pytest.approx(0.5)


def test_reads_the_2020_format():
    mosaic = read_mosaic(REAL_2020)

    first = mosaic.detections.iloc[0].to_dict()
    assert first["observed_at"] == pd.Timestamp("2020-05-15 09:08:42", tz="UTC")
    assert (first["lat"], first["lon"]) == (46.6056132, -45.90433)
    assert (first["length_m"], first["area_m2"], first["icedist_km"]) == (340.0, 43193.0, 934.0)
    assert pd.isna(first["ais_km"])
    assert first["sat"] == "Sentinel-1"
    assert len(mosaic.detections) == 5
    assert sorted(mosaic.frames) == [
        utc("2020-05-14 10:04:01"),
        utc("2020-05-14 10:04:51"),
        utc("2020-05-15 09:08:42"),
    ]


def test_reads_ais_chk_stored_as_a_number(tmp_path):
    path = write_mosaic(
        tmp_path,
        "202603291030-202604051023",
        [
            Detection("2026-04-05 10:23:01", 47.1, -61.7, ais_chk=29.3),
            Detection("2026-04-05 10:23:01", 47.2, -61.8, ais_chk=None),
        ],
        [],
        ais_chk_as_number=True,
    )

    ais_km = read_mosaic(path).detections["ais_km"]

    assert ais_km.iloc[0] == 29.3
    assert pd.isna(ais_km.iloc[1])


def test_keeps_only_detections_in_the_region_and_frames_touching_it(tmp_path):
    inside = [(43.0, -66.0), (60.999, -45.001)]
    outside = [(61.0, -50.0), (50.0, -45.0), (42.999, -50.0), (50.0, -66.001), (66.6, -53.5)]
    straddling = box_ring(-47.0, 50.0, -43.0, 52.0)
    path = write_mosaic(
        tmp_path,
        "202605080952-202605150946",
        [Detection("2026-05-15 09:46:18", lat, lon) for lat, lon in inside + outside],
        [
            Frame("20260515_094618", [box_ring(-56.0, 47.0, -55.0, 48.0)]),
            Frame("20260515_094643", [straddling]),
            Frame("20260515_094708", [box_ring(-40.0, 62.0, -38.0, 63.0)]),
        ],
    )

    mosaic = read_mosaic(path)

    assert list(zip(mosaic.detections["lat"], mosaic.detections["lon"], strict=True)) == inside
    assert sorted(mosaic.frames) == [utc("2026-05-15 09:46:18"), utc("2026-05-15 09:46:43")]
    # A frame that touches the region is kept whole.
    assert mosaic.frames[utc("2026-05-15 09:46:43")].equals(shapely.Polygon(straddling))


def test_F5_detection_in_several_files_is_kept_once(tmp_path):
    repeated = Detection("2026-05-08 09:52:00", 50.1, -52.1)
    earlier = write_mosaic(
        tmp_path,
        "202605010900-202605080952",
        [repeated, Detection("2026-05-08 09:52:00", 50.2, -52.2)],
        [],
    )
    later = write_mosaic(
        tmp_path,
        "202605020900-202605090900",
        [repeated, Detection("2026-05-09 09:00:00", 50.3, -52.3)],
        [],
    )

    detections = extract_month([later, earlier]).detections.to_pandas()

    keys = list(zip(detections["observed_at"], detections["lat"], detections["lon"], strict=True))
    assert sorted(keys) == [
        (pd.Timestamp("2026-05-08 09:52:00", tz="UTC"), 50.1, -52.1),
        (pd.Timestamp("2026-05-08 09:52:00", tz="UTC"), 50.2, -52.2),
        (pd.Timestamp("2026-05-09 09:00:00", tz="UTC"), 50.3, -52.3),
    ]


def test_F5_frame_in_several_files_is_the_union_of_its_polygons(tmp_path):
    # A later file carries the same frame clipped by newer looks.
    earlier = write_mosaic(
        tmp_path,
        "202605010900-202605080952",
        [],
        [Frame("20260508_095200", [box_ring(-56.0, 47.0, -55.0, 48.0)])],
    )
    later = write_mosaic(
        tmp_path,
        "202605020900-202605090900",
        [],
        [
            Frame("20260508_095200", [box_ring(-55.0, 47.0, -54.0, 48.0)]),
            Frame("20260509_090000", [box_ring(-60.0, 50.0, -59.0, 51.0)]),
        ],
    )

    frames = extract_month([earlier, later]).frames.to_pylist()

    assert [frame["frame_time"] for frame in frames] == [
        utc("2026-05-08 09:52:00"),
        utc("2026-05-09 09:00:00"),
    ]
    union = shapely.from_wkb(frames[0]["geometry"])
    assert union.equals(shapely.box(-56.0, 47.0, -54.0, 48.0))


@pytest.mark.parametrize(
    "field",
    [
        "RECDAT",
        "lat",
        "lon",
        "IA_BLN",
        "BRGARE",
        "sig_hh",
        "sig_hv",
        "ib_score",
        "ais_chk",
        "sat",
        "date_time",
    ],
)
def test_F9_missing_required_field_stops_with_the_file_and_field(tmp_path, field):
    path = write_mosaic(
        tmp_path,
        "202605080952-202605150946",
        [Detection("2026-05-15 09:46:18", 50.0, -50.0)],
        [Frame("20260515_094618", [box_ring(-51.0, 49.0, -49.0, 51.0)])],
        without_field=field,
    )

    with pytest.raises(MosaicFormatError) as error:
        extract_month([path])

    assert path.name in str(error.value)
    assert field in str(error.value)


def test_F9_missing_icedist_km_is_written_as_null(tmp_path):
    path = write_mosaic(
        tmp_path,
        "202605080952-202605150946",
        [Detection("2026-05-15 09:46:18", 50.0, -50.0, ais_chk="12.5")],
        [],
        without_field="icedist_km",
    )

    detections = extract_month([path]).detections.to_pandas()

    assert list(detections.columns) == DETECTION_COLUMNS
    assert detections["icedist_km"].isna().all()
    assert detections["ais_km"].tolist() == [12.5]


# Frame 20210706_093116 of iceberg_point_iw_mosaic_202107060834-202107130923.zip, whose newer
# looks clipped it to slivers. Rings 2 and 4 enclose no area, as they run out and back along one
# line, and pyshp's ring organiser stopped the 2021 fetch on ring 2. Ring 0 nearly does so too:
# it encloses 2e-14 square degrees, about a ten-thousandth of a square metre.
SLIVER_FRAME_RINGS = [
    [
        (-45.975476719361, 56.832567078909),
        (-45.975476719362, 56.832567078908),
        (-45.999118388276, 56.772787030817),
        (-45.975476719361, 56.832567078909),
    ],
    [
        (-48.012132823192, 56.719074168159),
        (-48.172216291978, 56.735142978994),
        (-48.13741049365, 56.731670299977),
        (-48.012132823192, 56.719074168159),
    ],
    [
        (-48.127324328331, 56.730661788574),
        (-48.082444482126, 56.726162365877),
        (-48.082410816311, 56.726247820416),
        (-48.082444482126, 56.726162365877),
        (-48.127324328331, 56.730661788574),
    ],
    [
        (-48.083491981416, 56.726356452199),
        (-48.012810238961, 56.719230830167),
        (-47.852802026813, 56.702948647276),
        (-48.012810238961, 56.719230830167),
        (-48.17295678788, 56.735306472645),
        (-48.083491981416, 56.726356452199),
    ],
    [
        (-47.852802026813, 56.702948647276),
        (-47.69293381807, 56.686460224387),
        (-47.612857626092, 56.678121772274),
        (-47.69293381807, 56.686460224387),
        (-47.852802026813, 56.702948647276),
    ],
]


def shoelace_area(ring: list[tuple[float, float]]) -> float:
    return (
        abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:], strict=False))) / 2
    )


def test_reads_a_frame_with_rings_that_enclose_no_area(tmp_path):
    path = write_mosaic(
        tmp_path,
        "202107060834-202107130923",
        [],
        [
            Frame("20210706_093116", SLIVER_FRAME_RINGS),
            Frame("20210706_093141", [box_ring(-50.0, 56.0, -49.0, 57.0)]),
        ],
    )

    frames = read_mosaic(path).frames

    assert sorted(frames) == [utc("2021-07-06 09:31:16"), utc("2021-07-06 09:31:41")]
    # What is left is, to a millionth, the two thin triangles, rings 1 and 3.
    triangles = shoelace_area(SLIVER_FRAME_RINGS[1]) + shoelace_area(SLIVER_FRAME_RINGS[3])
    assert frames[utc("2021-07-06 09:31:16")].area == pytest.approx(triangles, rel=1e-6)
    assert frames[utc("2021-07-06 09:31:41")].area == pytest.approx(1.0)


# The rings of the sliver frame that run out and back along one line.
COLLAPSED_RINGS = [SLIVER_FRAME_RINGS[2], SLIVER_FRAME_RINGS[4]]


def test_a_frame_whose_rings_enclose_no_area_is_left_out_and_counted(tmp_path):
    path = write_mosaic(
        tmp_path,
        "202107060834-202107130923",
        [],
        [
            Frame("20210706_093116", COLLAPSED_RINGS),
            Frame("20210706_093141", [box_ring(-50.0, 56.0, -49.0, 57.0)]),
            # Also without area, but off East Greenland, outside the box: not counted.
            Frame(
                "20210706_093206", [[(-30.0, 70.0), (-30.5, 70.5), (-30.2, 70.2), (-30.0, 70.0)]]
            ),
        ],
    )

    mosaic = read_mosaic(path)
    month = extract_month([path])

    assert sorted(mosaic.frames) == [utc("2021-07-06 09:31:41")]
    assert mosaic.frames_without_area == {utc("2021-07-06 09:31:16")}
    assert month.frames.num_rows == 1
    assert month.frames_without_area == 1


def test_a_frame_without_area_in_one_file_and_with_area_in_another_is_not_left_out(tmp_path):
    earlier = write_mosaic(
        tmp_path, "202107060834-202107130923", [], [Frame("20210706_093116", COLLAPSED_RINGS)]
    )
    later = write_mosaic(
        tmp_path,
        "202107070834-202107140923",
        [],
        [Frame("20210706_093116", [box_ring(-48.0, 56.5, -47.5, 57.0)])],
    )

    month = extract_month([earlier, later])

    assert month.frames.column("frame_time").to_pylist() == [utc("2021-07-06 09:31:16")]
    assert month.frames_without_area == 0


def counter_clockwise(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return list(reversed(ring))


def test_a_counter_clockwise_ring_inside_an_outer_ring_is_a_hole(tmp_path):
    path = write_mosaic(
        tmp_path,
        "202505080947-202505150938",
        [],
        [
            Frame(
                "20250513_095751",
                [
                    box_ring(-52.0, 50.0, -50.0, 52.0),
                    counter_clockwise(box_ring(-51.5, 50.5, -51.0, 51.0)),
                ],
            )
        ],
    )

    outline = read_mosaic(path).frames[utc("2025-05-13 09:57:51")]

    assert outline.area == pytest.approx(4.0 - 0.25)
    assert not outline.contains(shapely.Point(-51.25, 50.75))


def test_counter_clockwise_rings_outside_every_outer_ring_are_imaged_area(tmp_path):
    # Copernicus writes many outer rings counter-clockwise.
    path = write_mosaic(
        tmp_path,
        "202505080947-202505150938",
        [],
        [
            Frame(
                "20250513_095751",
                [
                    box_ring(-52.0, 50.0, -51.0, 51.0),
                    counter_clockwise(box_ring(-50.0, 50.0, -49.0, 51.0)),
                ],
            ),
            Frame("20250513_095816", [counter_clockwise(box_ring(-48.0, 50.0, -47.0, 51.0))]),
        ],
    )

    frames = read_mosaic(path).frames

    assert frames[utc("2025-05-13 09:57:51")].area == pytest.approx(2.0)
    assert frames[utc("2025-05-13 09:58:16")].area == pytest.approx(1.0)


def test_F9_frame_with_a_coordinate_that_is_not_a_number_stops_with_the_file_and_frame(tmp_path):
    ring = box_ring(-52.0, 50.0, -51.0, 51.0)
    ring[1] = (float("nan"), 51.0)
    path = write_mosaic(
        tmp_path, "202505080947-202505150938", [], [Frame("20250513_095751", [ring])]
    )

    with pytest.raises(MosaicFormatError) as error:
        read_mosaic(path)

    assert path.name in str(error.value)
    assert "20250513_095751" in str(error.value)
