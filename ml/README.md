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

## Forecast

`iceberg_forecast/` forecasts iceberg counts per box of ocean off Newfoundland and Labrador, following `docs/plans/2026-12-16-density-forecast.md`.

Fetch the Sentinel-1 IW detections for February to August, 2020 to 2026:

```bash
uv run python -m iceberg_forecast.fetch --years 2020-2026 --months 2-8
```

The Copernicus Marine login is `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`, taken from the environment and otherwise from the repo-root `.env`, which the fetch reads itself.
Do not use `uv run --env-file`: uv fails to parse that `.env` and prints one of its values in the warning.

Each month's zips go to a temporary folder and are deleted once `data/forecast/extracted/` holds the month's detections and frames in the box 43°N to 61°N, 66°W to 45°W.
A frame whose rings enclose no area has no outline and is left out, and the month's log line gives how many were.
A month whose `.done` file exists is skipped, so a stopped fetch picks up where it left off.
A month the server has no files for, such as February 2020, is named in a warning and left out, and a later run asks for it again.
Fetches for different years can run at the same time.

Then build the table, train and score, and forecast the week after the table:

```bash
uv run python -m iceberg_forecast.table
uv run python -m iceberg_forecast.train
uv run python -m iceberg_forecast.predict
```

`table` writes the cell-week table to `data/forecast/table/`.
A cell is a box 0.5° of latitude by 1.0° of longitude, named by its south-west corner, such as `47.5N 52.0W`.
The forecast region is the fetched box cut into 756 cells, less the 80 cells whose south edge is at or north of 57°N and whose west edge is at or east of 55°W: that corner is south-west Greenland's coastal ice, which is out of scope.
The table holds the other 676 cells, and detections in the corner are dropped before any other rule.
A pass is a run of radar frames less than 20 minutes apart.
`looks` is the sum over a week's passes of the share of the cell each pass imaged, so two full passes make 2.0.
`dots` is the detections counted in the cell that week, after dropping ships (F1), repeats within a pass (F2), fixed spots (F3) and listed fixed targets (F4).
`rate` is `dots / looks`, the bergs seen per full look, and is empty when `looks` is under 0.5: the cell was not imaged, which never means it held no bergs.
Only weeks whose seven days lie inside the fetched files are kept (F10).
The table stops with an error naming the year and month when a year's fetched months have a month missing between the first and the last, or when a `.done` file names no zip (F11).
Days the server has no file for inside a fetched month are allowed, and the cell-weeks they leave unimaged have no `rate`.
`cell_weeks_all_detections.parquet` counts every detection, `cell_weeks_no_ice_edge.parquet` leaves out detections 10 km or less from the ice edge, and `summary.json` gives, per year and over the region only, the weeks used and the weeks with any look, the totals, what each rule dropped, the share of null `ais_km`, each satellite's share of the counted dots, and the year's era relative to the November 2023 detector change.

`train` writes `results/forecast/metrics.json` and each run's fitted model to `data/forecast/models/`.
The model is scikit-learn's `HistGradientBoostingRegressor` with a Poisson loss, predicting next week's `rate` from this week's and the weeks before, the neighbouring cells, the region and a climatology from other years.
A neighbour in the cut corner counts as not imaged, like a neighbour off the edge of the box, so a mean over neighbours is over those in the region that were imaged.
Its forecast is capped at the largest label among the rows it was fitted on, because the Poisson loss's log link can run far past anything seen.
Its learning rate, depth and number of iterations are picked on 2025 by mean Poisson deviance, it is refit on 2020 to 2025, and it is scored once on 2026.
Persistence (next week equals this week), climatology (the cell's mean rate around that week in 2020 to 2025) and zero (no bergs anywhere) are scored on the same rows.
`metrics.json` holds three runs: `main`, `no_ice_edge` (the same on the table without ice-edge detections) and `after_detector_change` (train on 2024, pick on 2025, score on 2026).
For each run it gives the settings picked, the cap, and the mean absolute error, root mean squared error and mean Poisson deviance of each forecast on all scored rows and on active cells (20 or more dots in 2020 to 2024), the same by month, and the skill, `1 - score(model) / score(baseline)`, on each score against each baseline.
For the deviance every forecast is floored at 0.01, since a forecast of 0 has infinite deviance where a berg shows up.
A skill below zero means the model did worse than that baseline on that score.
No one score is the headline: most labels are zero, so the zero forecast's absolute error is close to persistence's while it forecasts nothing.
It also copies the per-year summary of the table, so a count in one year can be weighed against another.

The second run's scores on 2026, main run, all 12,318 scored rows, lower is better:

| Forecast | MAE | RMSE | Poisson deviance |
| --- | --- | --- | --- |
| Model | 0.797 | 3.602 | 1.448 |
| Persistence | 0.657 | 2.839 | 2.170 |
| Climatology | 1.161 | 4.583 | 2.423 |
| Zero | 0.657 | 3.196 | 7.494 |

The model beats climatology on all three scores, and it beats every baseline on Poisson deviance.
Part of that deviance win is that the model never forecasts near zero.
It does not beat persistence or the zero forecast on absolute or squared error, in any of the three runs.
Its skill against persistence is -0.21 on absolute error and -0.27 on squared error.
The run on the years after the detector change scores about the same as the main run.
So the pipeline works and is scored honestly, and the model is not yet more useful than "next week equals this week".

Three things in the data limit what the scores can say, and none of them is acted on yet:

- Sentinel-1D first appears on 17 April 2026 and carries 63% of the counted 2026 dots.
  In the 854 cell-weeks that one full pass of each imaged, 1D reported a mean of 3.86 dots against 1.91 for Sentinel-1C.
  So a 2026 `rate` depends on which satellite imaged the cell, and 2026 is not the same quantity the model was trained on.
- The south-western Gulf of St. Lawrence, at or west of 61°W and at or south of 49.5°N, has no dots in 2020 to 2023 and about 2,000 a year in 2025 and 2026.
  They are probably fishing boats without AIS.
  They carry 14% of the model's 2026 error, and removing them changes no ranking.
- 2021 is a real near-empty year in the region, with 1,183 counted dots.
  Every month of it is complete, and the same files hold 26,866 detections off Greenland.

`predict` writes `data/forecast/forecast_main_<year>-W<week>.csv` for the week after the last week in the table, one row per cell of the region the table ever imaged, highest forecast first.
`cell` names the cell, `latitude` and `longitude` are its centre, `forecast_rate` is the bergs per full look the model expects next week, and `this_week_rate` is the cell's rate in the table's last week, empty where it was not imaged.
Pass `--run no_ice_edge` or `--run after_detector_change` to forecast with another run's model.
