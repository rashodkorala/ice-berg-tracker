"""Train the chosen variant on every chip, export it to ONNX, and write the model card.

    uv run python -m iceberg_ml.export --data data/train.json --cv results/cv.json \
        --model-dir ../apps/api/models

The ONNX file takes raw decibel chips (n, 2, 75, 75) and returns the iceberg probability (n,).
The normalisation constants are inside the graph.
The model card (JSON) holds the cross-validation results the web page shows: aggregate numbers only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from iceberg_ml.data import SEED, load_chips
from iceberg_ml.model import VARIANTS_BY_NAME, Probability
from iceberg_ml.synthetic import synthetic_chip
from iceberg_ml.train import fit

MODEL_NAME = "iceberg_cnn"
PARITY_CHIPS = 20
PARITY_TOL = 1e-5


def rounded(value, digits: int = 4):
    """Cross-validation numbers, rounded so the card stays readable."""
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, list):
        return [rounded(v, digits) for v in value]
    if isinstance(value, dict):
        return {k: rounded(v, digits) for k, v in value.items()}
    return value


def export_onnx(model: Probability, path: Path) -> None:
    example = torch.zeros(1, 2, 75, 75)
    torch.onnx.export(
        model,
        (example,),
        str(path),
        input_names=["chips"],
        output_names=["iceberg_probability"],
        dynamic_shapes={"x": {0: torch.export.Dim("batch")}},
        external_data=False,
    )


def check_parity(model: Probability, session: ort.InferenceSession, x: np.ndarray) -> float:
    """Largest absolute difference between PyTorch and ONNX Runtime on the same chips."""
    with torch.no_grad():
        expected = model(torch.from_numpy(x)).numpy()
    (actual,) = session.run(None, {"chips": x})
    diff = float(np.abs(expected - actual).max())
    if diff > PARITY_TOL:
        raise SystemExit(f"ONNX differs from PyTorch by {diff:.2e}, above {PARITY_TOL:.0e}")
    return diff


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--cv", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--variant", choices=list(VARIANTS_BY_NAME))
    args = parser.parse_args()

    cv = json.loads(args.cv.read_text())
    by_loss = sorted(cv["variants"], key=lambda v: v["log_loss_mean"])
    chosen = args.variant or by_loss[0]["name"]
    chosen_cv = next(v for v in cv["variants"] if v["name"] == chosen)
    variant = VARIANTS_BY_NAME[chosen]

    chips = load_chips(args.data)
    print(f"training {chosen} on all {len(chips.y)} chips")
    result = fit(variant, chips.x, chips.y, seed=SEED)
    model = Probability(result.model.cpu(), variant.tta).eval()

    args.model_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.model_dir / f"{MODEL_NAME}.onnx"
    export_onnx(model, onnx_path)
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    rng = np.random.default_rng(SEED)
    sample = chips.x[rng.choice(len(chips.y), PARITY_CHIPS, replace=False)]
    diff = check_parity(model, session, sample)
    print(f"ONNX matches PyTorch on {PARITY_CHIPS} chips, max difference {diff:.2e}")

    (synthetic_p,) = session.run(None, {"chips": synthetic_chip()})[0]
    trained_at = datetime.now(UTC).date().isoformat()
    results = rounded(
        {
            "baselines": {
                name: {k: v for k, v in b.items() if k != "folds"}
                for name, b in cv["baselines"].items()
            },
            "variants": [
                {k: v for k, v in variant.items() if k not in ("learning_curves", "folds")}
                for variant in cv["variants"]
            ],
            "chosen_folds": chosen_cv["folds"],
            "confusion": chosen_cv["confusion"],
            "learning_curves": chosen_cv["learning_curves"],
        }
    )
    card = {
        "model_version": f"{chosen}-{trained_at}",
        "trained_at": trained_at,
        "onnx_sha256": hashlib.sha256(onnx_path.read_bytes()).hexdigest(),
        "onnx_bytes": onnx_path.stat().st_size,
        "input": "raw decibels, shape (n, 2, 75, 75): channel 0 HH, channel 1 HV",
        "output": "iceberg probability, shape (n,)",
        "final_training": {
            "chips": len(chips.y),
            "epochs": result.best_epoch,
            "parity_max_abs_diff": diff,
        },
        "synthetic_check_probability": float(synthetic_p),
        "chosen_variant": chosen,
        "n_chips": cv["n_chips"],
        "n_icebergs": cv["n_icebergs"],
        "n_folds": cv["n_folds"],
        **results,
    }
    card_path = args.model_dir / f"{MODEL_NAME}.json"
    card_path.write_text(json.dumps(card, indent=2) + "\n")
    print(f"wrote {onnx_path} ({card['onnx_bytes']} bytes) and {card_path}")


if __name__ == "__main__":
    main()
