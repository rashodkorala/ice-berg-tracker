"""Cross-validate the baselines and every CNN variant, and write aggregate results to JSON.

    uv run python -m iceberg_ml.experiments --data data/train.json --out results/cv.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from sklearn.metrics import confusion_matrix

from iceberg_ml import baselines
from iceberg_ml.data import SEED, Chips, folds, load_chips
from iceberg_ml.metrics import FoldScore, score, summarise
from iceberg_ml.model import VARIANTS, VARIANTS_BY_NAME, Probability, Variant
from iceberg_ml.train import device, fit, predict


def scores_dict(scores: list[FoldScore]) -> dict:
    return {
        **summarise(scores),
        "folds": [{"log_loss": s.log_loss, "accuracy": s.accuracy} for s in scores],
    }


def cross_validate(variant: Variant, chips: Chips) -> dict:
    fold_list = folds(chips.y)
    oof = np.zeros(len(chips.y))
    scores, curves, best_epochs = [], [], []
    start = time.perf_counter()
    for k, (train_idx, val_idx) in enumerate(fold_list):
        result = fit(variant, chips.x[train_idx], chips.y[train_idx], seed=SEED + k)
        oof[val_idx] = predict(Probability(result.model, variant.tta), chips.x[val_idx], device())
        scores.append(score(chips.y[val_idx], oof[val_idx]))
        curves.append({"train_loss": result.train_loss, "stop_loss": result.stop_loss})
        best_epochs.append(result.best_epoch)
        print(f"  {variant.name} fold {k}: {scores[-1]} best epoch {result.best_epoch}")
    tn, fp, fn, tp = confusion_matrix(chips.y, oof >= 0.5, labels=[0, 1]).ravel()
    return {
        **variant.to_dict(),
        **scores_dict(scores),
        "best_epochs": best_epochs,
        "seconds": round(time.perf_counter() - start, 1),
        "confusion": {
            "ship_as_ship": int(tn),
            "ship_as_iceberg": int(fp),
            "iceberg_as_ship": int(fn),
            "iceberg_as_iceberg": int(tp),
        },
        "learning_curves": curves,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--variants", nargs="*", choices=list(VARIANTS_BY_NAME))
    args = parser.parse_args()

    chips = load_chips(args.data)
    fold_list = folds(chips.y)
    print(f"{len(chips.y)} chips, {chips.y.sum()} icebergs, device {device()}")

    results = {
        "n_chips": len(chips.y),
        "n_icebergs": int(chips.y.sum()),
        "n_folds": len(fold_list),
        "baselines": {
            "prior": scores_dict(baselines.prior(chips, fold_list)),
            "logistic": scores_dict(baselines.logistic(chips, fold_list)),
        },
        "variants": [],
    }
    for name, b in results["baselines"].items():
        print(f"{name}: {b['log_loss_mean']:.4f} log loss, {b['accuracy_mean']:.4f} accuracy")

    chosen = [VARIANTS_BY_NAME[n] for n in args.variants] if args.variants else VARIANTS
    for variant in chosen:
        print(f"{variant.name}: {variant.label}")
        results["variants"].append(cross_validate(variant, chips))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
