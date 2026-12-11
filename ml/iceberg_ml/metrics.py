from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.metrics import accuracy_score, log_loss


@dataclass(frozen=True)
class FoldScore:
    log_loss: float
    accuracy: float


def score(y: np.ndarray, p: np.ndarray) -> FoldScore:
    return FoldScore(
        log_loss=float(log_loss(y, p, labels=[0, 1])),
        accuracy=float(accuracy_score(y, p >= 0.5)),
    )


def summarise(scores: list[FoldScore]) -> dict[str, float]:
    """Mean and standard deviation across folds."""
    ll = np.array([s.log_loss for s in scores])
    acc = np.array([s.accuracy for s in scores])
    return {
        "log_loss_mean": float(ll.mean()),
        "log_loss_std": float(ll.std(ddof=1)),
        "accuracy_mean": float(acc.mean()),
        "accuracy_std": float(acc.std(ddof=1)),
    }
