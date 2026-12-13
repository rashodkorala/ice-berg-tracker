"""Build the land mask the seed uses to drop detections on land.

Usage:
    pnpm --filter api land-mask                        # downloads the OSM land polygons (930 MB)
    pnpm --filter api land-mask --osm-zip <path to land-polygons-split-4326.zip>

Reads OpenStreetMap's land polygons, split into 1-degree pieces by osmdata.openstreetmap.de,
keeps every polygon that reaches latitudes 40 to 90, makes invalid ones valid and writes the
mask to LAND_MASK_PATH, or to --out. Vertices are kept exactly: no simplification, no buffer.
"""
from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import shapefile
import shapely
from numpy.typing import NDArray
from shapely.geometry import shape

from app.config import get_settings
from app.data.land_mask import LandMaskInfo, write_land_mask
from app.logging_config import configure_logging

logger = logging.getLogger("build_land_mask")

OSM_URL = "https://osmdata.openstreetmap.de/download/land-polygons-split-4326.zip"
OSM_LAYER = "land-polygons-split-4326/land_polygons"
OSM_README = "land-polygons-split-4326/README.txt"
# Copernicus detections reach from the Grand Banks (about 44N) to the Arctic Ocean.
LAT_MIN, LAT_MAX = 40.0, 90.0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the land mask from OSM land polygons")
    parser.add_argument(
        "--osm-zip",
        type=Path,
        help=f"A downloaded land-polygons-split-4326.zip; without it, {OSM_URL} is downloaded.",
    )
    parser.add_argument(
        "--out", type=Path, help="Where to write the mask (default: LAND_MASK_PATH)."
    )
    # Like seed_db: drop the lone `--` that a package-manager wrapper may forward.
    return parser.parse_args([a for a in sys.argv[1:] if a != "--"])


def build(osm_zip: Path | None, out: Path) -> None:
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        zip_path = osm_zip or _download(OSM_URL, work)
        osm_data_date = _extract(zip_path, work)
        polygons = _read_polygons(work / "land_polygons.shp")

    info = LandMaskInfo(
        lat_min=LAT_MIN,
        lat_max=LAT_MAX,
        source=f"OpenStreetMap land polygons ({OSM_URL})",
        license="© OpenStreetMap contributors, Open Database License (ODbL) 1.0",
        osm_data_date=osm_data_date,
        built_at=datetime.now(UTC),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    write_land_mask(out, polygons, info)
    logger.info(
        "Wrote %s: %d polygons, %d vertices, %.0f MB, OSM data of %s, in %.0f s",
        out,
        len(polygons),
        int(shapely.get_num_coordinates(polygons).sum()),
        out.stat().st_size / 1e6,
        osm_data_date,
        time.monotonic() - started,
    )


def _download(url: str, out_dir: Path) -> Path:
    path = out_dir / url.rsplit("/", 1)[-1]
    logger.info("Downloading %s", url)
    with urllib.request.urlopen(url, timeout=60) as response, path.open("wb") as file:
        shutil.copyfileobj(response, file, 16 << 20)
    logger.info("Downloaded %.0f MB", path.stat().st_size / 1e6)
    return path


def _extract(zip_path: Path, out_dir: Path) -> str:
    """Unpack the shapefile into `out_dir`; returns the date of the OSM data it holds.

    pyshp can read a shapefile inside a zip, but it reads each member into memory first,
    and the .shp is 1.3 GB.
    """
    with zipfile.ZipFile(zip_path) as archive:
        readme = archive.read(OSM_README).decode()
        for ext in (".shp", ".shx", ".dbf"):
            with archive.open(OSM_LAYER + ext) as src, (out_dir / f"land_polygons{ext}").open(
                "wb"
            ) as dst:
                shutil.copyfileobj(src, dst, 16 << 20)
    date = re.search(r"Date of the data used is (\S+)", readme)
    if date is None:
        raise ValueError(f"{OSM_README} in {zip_path} does not say the date of its data.")
    return date.group(1)


def _read_polygons(shp: Path) -> NDArray[np.object_]:
    with shapefile.Reader(shp) as reader:
        polygons = np.array(
            [
                shape(record.__geo_interface__)
                for record in reader.iterShapes(bbox=(-180.0, LAT_MIN, 180.0, LAT_MAX))
            ],
            dtype=object,
        )
    invalid = ~shapely.is_valid(polygons)
    polygons[invalid] = shapely.make_valid(polygons[invalid])
    logger.info(
        "Read %d polygons reaching latitudes %g to %g; made %d invalid ones valid",
        len(polygons),
        LAT_MIN,
        LAT_MAX,
        int(invalid.sum()),
    )
    return polygons


def main() -> None:
    args = _parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    build(args.osm_zip, args.out or settings.land_mask_path)


if __name__ == "__main__":
    main()
