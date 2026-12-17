"""The ocean the forecast covers: 43N to 61N, 66W to 45W, which leaves out Cape Farewell."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import shapely


@dataclass(frozen=True)
class Box:
    """A latitude-longitude box in degrees, west longitudes negative."""

    south: float
    north: float
    west: float
    east: float

    def contains(self, lat: npt.ArrayLike, lon: npt.ArrayLike) -> npt.NDArray[np.bool_]:
        """Whether each point lies in the box.

        The south and west edges are inside and the north and east edges are not, so a grid
        of boxes cut from this one puts every point in exactly one box.
        """
        lat, lon = np.asarray(lat), np.asarray(lon)
        return (lat >= self.south) & (lat < self.north) & (lon >= self.west) & (lon < self.east)

    @property
    def polygon(self) -> shapely.Polygon:
        return shapely.box(self.west, self.south, self.east, self.north)


REGION = Box(south=43.0, north=61.0, west=-66.0, east=-45.0)
