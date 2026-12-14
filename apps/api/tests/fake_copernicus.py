"""A stand-in for the Copernicus Marine toolbox's download, offline.

It lists file names per dataset and, for a download filter, serves every listed file the
filter matches. A file holds its feed's fixture, cut from the real 2026-04-25 mosaic,
renamed to the listed name.
"""
from __future__ import annotations

import fnmatch
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import shapefile

from app.data import copernicus_fetcher
from app.data.copernicus_fetcher import FEED_BY_KEY, CopernicusLogin

FIXTURES = Path(__file__).parent / "fixtures"
PRODUCT_ROOT = "s3://mdl-native-09/native/SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007/"
LOGIN = CopernicusLogin(username="user", password="secret")


@dataclass(frozen=True)
class Dataset:
    root: str
    fixture: Path


DATASETS = {
    "cmems_sat-si_arc_berg-point_nrt_iw_d": Dataset(
        root=PRODUCT_ROOT + "cmems_sat-si_arc_berg-point_nrt_iw_d_202007/",
        fixture=FIXTURES / "iceberg_point_iw_mosaic_202604180922-202604250917.zip",
    ),
    "cmems_sat-si_arc_berg-point_nrt_ew_d": Dataset(
        root=PRODUCT_ROOT + "cmems_sat-si_arc_berg-point_nrt_ew_d_202007/",
        fixture=FIXTURES / "iceberg_point_ew_mosaic_202604210444-202604250415.zip",
    ),
    "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr": Dataset(
        root=PRODUCT_ROOT + "cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr_202511/",
        fixture=FIXTURES / "iceberg_point_rcmln_mosaic_202604210717-202604250231.zip",
    ),
}


def dataset_id(feed: str) -> str:
    return FEED_BY_KEY[feed].dataset_id


def fixture(feed: str) -> Path:
    """The feed's real 2026-04-25 mosaic, cut down."""
    return DATASETS[dataset_id(feed)].fixture


@dataclass
class FakeCopernicus:
    # File keys under each dataset's root, such as "2026/12/<name>.zip", by dataset id.
    listing: dict[str, list[str]]
    # Another mosaic to serve under a file name instead of the dataset's fixture.
    content: dict[str, Path] = field(default_factory=dict)
    # File names whose download fails.
    failing: set[str] = field(default_factory=set)
    # File names served as bytes that are not a zip.
    corrupt: set[str] = field(default_factory=set)
    # Names of the files served, in order.
    served: list[str] = field(default_factory=list)

    def get(
        self,
        *,
        dataset_id: str,
        username: str,
        password: str,
        filter: str,
        output_directory: Path,
        **_options: Any,
    ) -> SimpleNamespace:
        """What `copernicusmarine.get` returns: the downloaded files' paths."""
        assert (username, password) == (LOGIN.username, LOGIN.password)
        dataset = DATASETS[dataset_id]
        files = []
        for key in self.listing.get(dataset_id, []):
            if not fnmatch.fnmatchcase(dataset.root + key, filter):
                continue
            name = Path(key).name
            if name in self.failing:
                raise ConnectionError(f"Connection reset while downloading {name}")
            path = Path(output_directory) / name
            if name in self.corrupt:
                path.write_bytes(b"not a zip")
            else:
                serve_as(self.content.get(name, dataset.fixture), path)
            self.served.append(name)
            files.append(SimpleNamespace(file_path=path))
        return SimpleNamespace(files=files)


def install(monkeypatch: Any, fake: FakeCopernicus) -> FakeCopernicus:
    monkeypatch.setattr(copernicus_fetcher.copernicusmarine, "get", fake.get)
    return fake


def serve_as(mosaic: Path, path: Path) -> Path:
    """Copy `mosaic` to `path`, renaming its layers to match, as a real file names them."""
    window = mosaic.stem.rsplit("_", 1)[1]
    new_window = path.stem.rsplit("_", 1)[1]
    with zipfile.ZipFile(mosaic) as src, zipfile.ZipFile(path, "w") as dst:
        for member in src.namelist():
            renamed = member.replace(mosaic.stem, path.stem).replace(window, new_window)
            dst.writestr(renamed, src.read(member))
    return path


def write_empty_mosaic(path: Path) -> Path:
    """A mosaic with the fixtures' point layer and no detections."""
    source = fixture("ew")
    with shapefile.Reader(f"{source}/{source.stem}.shp") as reader:
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        writer = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=reader.shapeType)
        writer.fields = list(reader.fields[1:])
        writer.close()
    with zipfile.ZipFile(path, "w") as dst:
        for suffix, data in ((".shp", shp), (".shx", shx), (".dbf", dbf)):
            dst.writestr(path.stem + suffix, data.getvalue())
    return path
