"""Structured-ish logging setup used by the API and data pipeline scripts."""
from __future__ import annotations

import logging
import sys
import time

_CONFIGURED = False


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once with a consistent format."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    # The Copernicus Marine toolbox sets every formatter to UTC on import, which would
    # print UTC times with the local %z offset.
    formatter.converter = time.localtime
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(numeric_level)

    logging.getLogger("pymongo").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # The Copernicus Marine toolbox adds its own stderr handler on import, so its lines
    # would print twice; send them through the root handler only.
    logging.getLogger("copernicusmarine").handlers.clear()

    _CONFIGURED = True
