# Iceberg or ship? training

Trains the CNN behind `/classify`, following `docs/plans/2026-12-10-classifier.md`.
This is its own uv project, so `torch` never reaches the API's lockfile.

## Data

Download `train.json` from the Statoil/C-CORE Iceberg Classifier Challenge on Kaggle and put it in `ml/data/`, which git ignores.
The competition rules (7B) forbid publishing the chips: never commit them, put them in test fixtures, or show them on the site.

## Run

Cross-validate the baselines and every CNN variant (about 15 minutes on Apple MPS):

```bash
uv run python -m iceberg_ml.experiments --data data/train.json --out results/cv.json
```

Train the best variant on all chips, export it, and write the model card the API serves:

```bash
uv run python -m iceberg_ml.export --data data/train.json --cv results/cv.json --model-dir ../apps/api/models
```

Pass `--variant <name>` to export a variant other than the lowest log loss.

## What it does

- `data.py` loads the chips as `(n, 2, 75, 75)` decibels (HH, HV) and drops the incidence angle, whose missing values all belong to ships.
- Every model uses the same 5 stratified folds (seed 42).
- Each CNN takes its normalisation from its training folds and stops early on a 15% slice of them, so the scored fold never touches training.
- `results/cv.json` holds aggregate numbers only: fold scores, confusion counts, learning curves.
- `export.py` writes `iceberg_cnn.onnx`, which takes raw decibels with the normalisation inside the graph, and `iceberg_cnn.json`, the model card.
  It fails if ONNX Runtime and PyTorch differ by more than 1e-5 on 20 chips.
- `synthetic.py` builds a made-up chip; the card records the model's answer for it, and the API test checks the served model gives the same.
