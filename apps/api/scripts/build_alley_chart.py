"""Build the static geometry of the landing page's chart of Iceberg Alley.

The chart covers the Labrador and Newfoundland coast from Hopedale to Torbay. It draws the
OpenStreetMap coastline, offshore distance rings at 10, 30, 60 and 100 km, the towns, the place
names and the Labrador Current. This week's bergs are not baked in: the website projects them from
the live API with the same projection, whose constants are written into the asset.

Projection: Lambert azimuthal equal-area centred on 55.0° W 51.2° N, in km.
The surveyed stretch (the focus) is 1600 by 1100 km around the centre: the front page counts and
describes only the bergs inside it, and centres the chart on it. The geometry is drawn over a larger
frame, 3000 by 1900 km, so wide screens can show more coast around the focus.
Chart coordinates put the origin at the frame's top-left corner with y pointing down, as in SVG.

usage (from apps/api):
    uv run --group ingest python scripts/build_alley_chart.py LAND_MASK_PARQUET [OUT_JSON]

LAND_MASK_PARQUET is the OSM land-mask file that build_land_mask.py writes (WKB geometry column).
OUT_JSON defaults to apps/web/src/lib/alley-chart.json. Rerunning overwrites it with the same bytes.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import shapely
from shapely import wkb
from shapely.geometry import box

CENTRE_LON, CENTRE_LAT = -55.0, 51.2
FOCUS_W_KM, FOCUS_H_KM = 1600, 1100
FRAME_W_KM, FRAME_H_KM = 3000, 1900
EARTH_RADIUS_KM = 6371.0
RING_KM = (10, 30, 60, 100)
# Towns where people go to see icebergs, and the chart's place names: (name, lon, lat).
PLACES = [
    ("HOPEDALE", -60.2089, 55.4572),
    ("BATTLE HARBOUR", -55.5833, 52.2667),
    ("ST. ANTHONY", -55.5833, 51.36),
    ("TWILLINGATE", -54.7667, 49.6833),
    ("BONAVISTA", -53.1147, 48.6497),
    ("TORBAY", -52.7314, 47.6567),
    ("LABRADOR", -62.0, 53.4),
    ("NEWFOUNDLAND", -56.9, 48.6),
    ("LABRADOR SEA", -50.0, 55.0),
    # The name of the surveyed water itself, set in the open sea east of the current. Charts under
    # 760 px wide have no room for it there, so they set it on two lines further north.
    ("ICEBERG ALLEY", -49.2, 50.2),
    ("ICEBERG ALLEY (NARROW)", -51.9, 54.9),
]
# A schematic of the Labrador Current's inshore branch, north to south: (lon, lat).
CURRENT = [(-58.6, 56.2), (-57.0, 54.9), (-55.3, 53.6), (-54.0, 52.4),
           (-52.9, 51.1), (-52.1, 49.8), (-51.6, 48.6), (-51.6, 47.3)]

LON0, LAT0 = np.radians(CENTRE_LON), np.radians(CENTRE_LAT)


def project(lon, lat):
    """Lambert azimuthal equal-area, km east and north of the centre."""
    dl, p = np.radians(lon) - LON0, np.radians(lat)
    k = np.sqrt(2 / (1 + np.sin(LAT0) * np.sin(p) + np.cos(LAT0) * np.cos(p) * np.cos(dl)))
    x = EARTH_RADIUS_KM * k * np.cos(p) * np.sin(dl)
    y = EARTH_RADIUS_KM * k * (np.cos(LAT0) * np.sin(p) - np.sin(LAT0) * np.cos(p) * np.cos(dl))
    return x, y


FRAME = box(-FRAME_W_KM / 2, -FRAME_H_KM / 2, FRAME_W_KM / 2, FRAME_H_KM / 2)
# Polygon edges along the frame are clipping artefacts, not coastline: drop them.
FRAME_EDGE = FRAME.exterior.buffer(2)


def to_chart(x, y):
    return round(x + FRAME_W_KM / 2), round(FRAME_H_KM / 2 - y)


def svg_number_pair(dx, dy):
    # A minus sign separates numbers on its own, which keeps the path short.
    out = ""
    for n in (dx, dy):
        out += str(n) if n < 0 or not out else f",{n}"
    return out


def relative_path(coords):
    """One SVG subpath with relative moves, the shortest text for a long integer polyline."""
    pts = [to_chart(x, y) for x, y in coords]
    deduped = [pts[0]] + [p for prev, p in zip(pts, pts[1:], strict=False) if p != prev]
    if len(deduped) < 2:
        return ""
    x0, y0 = deduped[0]
    steps = []
    for (ax, ay), (bx, by) in zip(deduped, deduped[1:], strict=False):
        pair = svg_number_pair(bx - ax, by - ay)
        steps.append(pair if pair.startswith("-") or not steps else " " + pair)
    return f"M{x0},{y0}l" + "".join(steps)


def outline_path(geom, min_length_km=8):
    boundary = geom.boundary.difference(FRAME_EDGE)
    parts = []
    for line in getattr(boundary, "geoms", [boundary]):
        if line.is_empty or line.length < min_length_km:
            continue
        parts.append(relative_path(np.asarray(line.coords)))
    return "".join(parts)


def load_land(parquet_path):
    table = pq.read_table(parquet_path, columns=["geometry"])
    geoms = wkb.loads(np.array(table.column("geometry").to_pylist(), dtype=object))
    # A little larger than the frame, which spans 80.5° to 29.4° W and 41.0° to 59.7° N.
    lonlat_box = box(-83, 40, -27, 61)
    near = geoms[shapely.STRtree(geoms).query(lonlat_box, predicate="intersects")]
    near = shapely.simplify(shapely.intersection(near, lonlat_box), 0.004)
    near = near[shapely.area(near) > 0.0003]  # islets too small to see at this scale
    land = shapely.transform(
        shapely.union_all(near), lambda c: np.column_stack(project(c[:, 0], c[:, 1]))
    )
    return land.intersection(FRAME).simplify(1.0)


def build(parquet_path):
    land = load_land(parquet_path)
    rings = []
    for km in RING_KM:
        ring = land.buffer(km, quad_segs=4).intersection(FRAME).simplify(2)
        rings.append({"km": km, "d": outline_path(ring)})
    places = {}
    for name, lon, lat in PLACES:
        places[name] = [*to_chart(*project(lon, lat)), lat, lon]
    current = [to_chart(*project(lon, lat)) for lon, lat in CURRENT]
    return {
        "projection": {
            "centreLon": CENTRE_LON,
            "centreLat": CENTRE_LAT,
            "earthRadiusKm": EARTH_RADIUS_KM,
        },
        "w": FRAME_W_KM,
        "h": FRAME_H_KM,
        "focus": {"w": FOCUS_W_KM, "h": FOCUS_H_KM},
        "land": outline_path(land),
        "rings": rings,
        "places": places,
        "current": current,
    }


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    parquet_path = Path(sys.argv[1])
    default_out = Path(__file__).resolve().parents[2] / "web/src/lib/alley-chart.json"
    out = Path(sys.argv[2]) if len(sys.argv) == 3 else default_out
    chart = build(parquet_path)
    out.write_text(json.dumps(chart, separators=(",", ":")) + "\n")
    print(f"wrote {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
