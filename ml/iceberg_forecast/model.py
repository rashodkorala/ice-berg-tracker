"""The fitted forecast, as the model files keep it.

It lives in a module of its own because `train` runs as `__main__`, and a class defined there
would be saved as `__main__.Model`, which `predict` cannot load.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor


@dataclass(frozen=True)
class Model:
    """The fitted gradient boosting model, whose forecast is capped at the largest label among
    the rows it was fitted on: the Poisson loss's log link can run far past anything seen."""

    regressor: HistGradientBoostingRegressor
    features: tuple[str, ...]
    cap: float

    def predict(self, rows: pd.DataFrame) -> npt.NDArray[np.float64]:
        return np.minimum(self.regressor.predict(rows[list(self.features)]), self.cap)
