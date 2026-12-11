import numpy as np


def synthetic_chip() -> np.ndarray:
    """A made-up chip, shape (1, 2, 75, 75) in decibels: a bright oval on a dark sea.

    It contains no competition data. apps/api/tests/test_classify_api.py builds the same chip
    and checks the API returns the probability the export saved for it.
    """
    yy, xx = np.mgrid[0:75, 0:75].astype(np.float64)
    blob = np.exp(-(((xx - 37) / 6) ** 2 + ((yy - 37) / 4) ** 2) / 2)
    hh = -24 + 16 * blob
    hv = -30 + 10 * blob
    return np.stack([hh, hv])[None].astype(np.float32)
