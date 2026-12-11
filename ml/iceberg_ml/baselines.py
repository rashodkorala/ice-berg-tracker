"""The two baselines the CNN has to beat."""

from __future__ import annotations

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from iceberg_ml.data import Chips
from iceberg_ml.metrics import FoldScore, score


def prior(chips: Chips, fold_list: list[tuple[np.ndarray, np.ndarray]]) -> list[FoldScore]:
    """Predict the training folds' iceberg share for every chip: the "learned nothing" floor."""
    scores = []
    for train_idx, val_idx in fold_list:
        p = chips.y[train_idx].mean()
        scores.append(score(chips.y[val_idx], np.full(len(val_idx), p)))
    return scores


def chip_features(x: np.ndarray) -> np.ndarray:
    """Max and mean of HH, HV and HH minus HV, per chip."""
    hh, hv = x[:, 0], x[:, 1]
    channels = [hh, hv, hh - hv]
    feats = [f(c.reshape(len(x), -1), axis=1) for c in channels for f in (np.max, np.mean)]
    return np.stack(feats, axis=1)


def logistic(chips: Chips, fold_list: list[tuple[np.ndarray, np.ndarray]]) -> list[FoldScore]:
    feats = chip_features(chips.x)
    scores = []
    for train_idx, val_idx in fold_list:
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        model.fit(feats[train_idx], chips.y[train_idx])
        scores.append(score(chips.y[val_idx], model.predict_proba(feats[val_idx])[:, 1]))
    return scores
