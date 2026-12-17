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

`iceberg_forecast/` forecasts next week's iceberg rate, the bergs seen per full radar look, in each box of ocean off Newfoundland and Labrador, following `docs/plans/2026-12-16-density-forecast.md`.
It is the offline stage: it fetches the detections, builds a table, scores forecasters on years they did not see and writes next week's forecast.
Serving the forecast from the API and drawing it on the site is a later stage.

### Region

A cell is a box 0.5° of latitude by 1.0° of longitude, named by its south-west corner, such as `47.5N 52.0W`.
The fetch covers the box 43°N to 61°N, 66°W to 45°W, which is 756 cells.
The forecast region leaves out two parts of that box and keeps 592 cells.
The first cut is the 80 cells whose south edge is at or north of 57°N and whose west edge is at or east of 55°W, which is south-west Greenland's coastal ice and out of scope.
The second cut is the 84 cells whose west edge is at or west of 61°W and whose south edge is at or south of 49.5°N, which is all water south of 50°N and west of 60°W.
Icebergs do not reach that water, and its detections in 2025 and 2026 are probably fishing boats.
The Gulf of St. Lawrence east of 60°W, the Strait of Belle Isle, all of Newfoundland's coast and the eastern Scotian Shelf stay in.
The table drops detections in either cut before any other rule.

### Commands

Run every command from `ml/`.
Each one prints its options with `--help`.

Fetch the Sentinel-1 IW detections for February to August, 2020 to 2026:

```bash
uv run python -m iceberg_forecast.fetch --years 2020-2026 --months 2-8
```

The Copernicus Marine login is `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`, taken from the environment and otherwise from the repo-root `.env`, which the fetch reads itself.
Do not use `uv run --env-file`, because uv fails to parse that `.env` and prints one of its values in the warning.
Each month's zips go to a temporary folder and are deleted once `data/forecast/extracted/` holds the month's detections and frames in the fetched box.
A frame whose rings enclose no area has no outline and is left out, and the month's log line gives how many were.
A month whose `.done` file exists is skipped, so a stopped fetch picks up where it left off.
A month the server has no files for, such as February 2020, is named in a warning and left out, and a later run asks for it again.
Fetches for different years can run at the same time.

Build the cell-week table:

```bash
uv run python -m iceberg_forecast.table
```

`table` writes `data/forecast/table/`, with one row per cell of the region and week.
A pass is a run of radar frames less than 20 minutes apart.
`looks` is the sum over a week's passes of the share of the cell each pass imaged, so two full passes make 2.0.
`dots` is the detections counted in the cell that week, after dropping ships (F1), repeats within a pass (F2), fixed spots (F3) and listed fixed targets (F4).
`rate` is `dots / looks`, the bergs seen per full look.
`rate` is empty when `looks` is under 0.5, which means the cell was not imaged and never means it held no bergs.
Only weeks whose seven days lie inside the fetched files are kept (F10).
The table stops with an error naming the year and month when a year's fetched months have a month missing between the first and the last, or when a `.done` file names no zip (F11).
Days the server has no file for inside a fetched month are allowed, and the cell-weeks they leave unimaged have no `rate`.
`cell_weeks_all_detections.parquet` counts every detection, and `cell_weeks_no_ice_edge.parquet` leaves out detections 10 km or less from the ice edge.
`summary.json` gives, per year and over the region only, the weeks used and the weeks with any look, the totals, what each rule dropped, the share of null `ais_km`, each satellite's share of the counted dots, and the year's era relative to the November 2023 detector change.

Score a forecaster on the three folds of the improvement round:

```bash
uv run python -m iceberg_forecast.folds --candidate shrunk_persistence
```

The candidates are `shrunk_persistence`, `second_run`, `sqrt`, `persistence`, `climatology` and `zero`.
Pass `--against <name>` to score a second method on the same rows with the paired noise of the difference, and `--json <path>` to also write the run as JSON.
The folds never read a year after 2025.

Fit and score the forecast:

```bash
uv run python -m iceberg_forecast.train
```

`train` fits on 2020 to 2025, scores 2026 once, and writes `results/forecast/metrics.json` and each run's fitted forecaster to `data/forecast/models/`.
Pass `--score-year 2025 --out <folder>` to fit on 2020 to 2024 and score 2025 instead, which rehearses the command without reading 2026.
`--out` writes `metrics.json` and `models/` to that folder, and `train` refuses another score year without it.

Forecast the week after the table:

```bash
uv run python -m iceberg_forecast.predict
```

`predict` reads the main run's forecaster, and `--run no_ice_edge` or `--run after_detector_change` reads another run's.
Pass `--out <folder>` to read the forecaster that `train --out <folder>` wrote.
`predict` says how many fitted years the climatology draws on, and for the main run's forecast of 2026-W36 it is 1 of 6, 2020, the only one that imaged weeks 35 to 37.
On the table to 2026, `--run after_detector_change` stops and writes nothing, saying that its fitted years 2024 and 2025 imaged weeks 6 to 34 only, so it has no climatology of weeks 35 to 37 to pull 2026-W35's rate toward.
A forecast for 2026-W36 from that run needs a table whose last week lies inside the fitted years' season, and `predict` does not fall back on another forecast.

Measure the satellites against each other and score 2026 again with their dots rescaled:

```bash
uv run python -m iceberg_forecast.satellites
```

`satellites` writes `results/forecast/satellite_sensitivity.json`.
It stops when its rerun of the main run on the unscaled table does not reproduce `results/forecast/metrics.json`.

### The forecast

The forecast is shrunk persistence, with no model.
Next week's rate in a cell is `a × this week's rate + (1 - a) × the climatology`, where the climatology is the cell's mean rate in this week and the two weeks after it, in the years the forecast was fitted on.
Where none of those years imaged the cell in those weeks, the climatology is the region's mean rate.
The weight `a` is the one with the least squared error over the fitting years, each year's rows forecast with a climatology from the other years, clipped to 0 to 1.
The fit on 2020 to 2025 gives `a` = 0.471 for the main run, 0.443 without ice-edge detections and 0.659 for 2024 and 2025 alone.
A cell that this week's table did not image has no forecast.

It was chosen in an improvement round on 2020 to 2025 alone, in which three folds scored 2023, 2024 and 2025 each with a fit on the years before it, an attempt was kept only if it raised the mean RMSE skill against persistence by 0.01 and by twice its paired noise, in at least two folds, with Poisson deviance below persistence's in every fold, and shrunk persistence, attempt 1 of 11, had the highest mean, +0.107, with none of the other 10, 9 of them models, beating it.
`results/forecast/decision.tsv` logs every attempt.

### 2026, scored once

2026, main run, all 10,645 scored rows, lower is better:

| Forecast | MAE | RMSE | Poisson deviance |
| --- | --- | --- | --- |
| Shrunk persistence | 0.875 | 3.186 | 1.682 |
| Persistence | 0.641 | 2.735 | 2.190 |
| Climatology | 1.237 | 4.799 | 2.493 |
| Zero | 0.648 | 3.138 | 7.341 |

Skill is `1 - score(forecast) / score(baseline)`, and a skill below zero means the forecast did worse than that baseline on that score.
No one score is the headline: most labels are zero, so the zero forecast's absolute error is close to persistence's while it forecasts nothing.

The round's result did not hold on 2026.
Shrunk persistence does not beat persistence on squared or absolute error in 2026, with skill -0.165 on RMSE and -0.367 on MAE.
It does beat persistence on Poisson deviance, with skill +0.23.
It beat persistence on squared error in each of 2023, 2024 and 2025, with RMSE skill +0.194, +0.089 and +0.036.
In 2026 it is level with the zero forecast on RMSE and beats climatology on all three scores.
The other two runs read the same way, with RMSE skill against persistence of -0.114 without ice-edge detections and -0.250 for the fit on 2024 and 2025 alone.
2026 had fewer bergs, later, than the cells' usual weeks, with a mean rate of 0.60 against 1.37 in 2025, so a forecast that is half climatology was pulled toward bergs that were not there.
No change is made on the strength of 2026, and a next method needs a year that has not been scored, which means the 2027 season.

The satellite run, in `results/forecast/satellite_sensitivity.json`, was made after 2026 was scored, uses 2026 information and is not a score of the forecast.
On the same cell-weeks, Sentinel-1D counted 2.13 times as many dots per full look as Sentinel-1C in 2026, with a 95% interval of 1.85 to 2.47, and Sentinel-1A counted 2.33 times as many in 2026, on only 49 pairs in which Sentinel-1C counted a dot, against 0.91 times in 2025.
With each satellite's 2026 dots divided by its ratio, persistence still has the lowest RMSE and shrunk persistence falls further behind it, with RMSE skill -0.59, while its deviance skill against persistence drops from +0.23 to -0.01.
So the satellite mix does not explain the loss in 2026: rescaling lowers 2026's rates, which takes them further from the climatology that shrunk persistence leans on.

### What limits the data

- On 30 November 2023 the Copernicus detector changed: it now removes ships with AIS tracks and sea-ice floes near the ice edge, and it reports finer lengths.
  Counts before and after that date are not the same quantity, and no feature uses length or area.
- Sentinel-1D first appears on 17 April 2026 and carries 61% of the counted 2026 dots in the region.
  So a 2026 `rate` depends on which satellite imaged the cell, as the satellite run measures.
- 2021 is a real near-empty year in the region, with 1,183 counted dots.
  Every month of it is complete, and the same files hold 26,866 detections off Greenland.
- The fixed target list of rule F4 was built from 2026 detections, and rule F3 finds fixed spots from 2020 to 2025 and drops them in every year.
  Both only remove rocks, and neither carries a label or a score.

### The forecast file

`predict` writes `forecast_<run>_<year>-W<week>.csv` to its `--out` folder, `data/forecast/` by default, for the week after the table's last week of the year the run scores.
It has one row per cell that any week of the table imaged, highest forecast first.

| Column | Meaning |
| --- | --- |
| `cell` | The cell's name. |
| `latitude`, `longitude` | The cell's centre. |
| `forecast_rate` | The bergs per full look the forecast expects next week. |
| `this_week_rate` | The cell's rate in the table's last week. |
| `forecast_status` | `forecast`, or `no forecast: not imaged in <week>` for a cell the table's last week did not image. |

A cell without a forecast reads `NA` in `forecast_rate` and `this_week_rate`, never a blank that could pass for 0, and comes last.

### metrics.json

`results/forecast/metrics.json` holds aggregate numbers only.

- `score_year`, `procedure` (its name and what it does), `baselines`, `score_names` and `deviance_floor`, the 0.01 every forecast is floored at for the deviance, since a forecast of 0 has infinite deviance where a berg shows up.
- `active_cells`: the cells with 20 or more dots in 2020 to 2024, 185 of them.
- `runs`: `main`, `no_ice_edge` (the table without ice-edge detections) and `after_detector_change` (fitted on 2024 and 2025 alone).
  Each run gives its `fitting_years`, `settings_chosen` (the weight `a`), its row counts, and `scores` and `scores_by_month` for all rows and for active cells.
  A score block gives the MAE, RMSE and Poisson deviance of `model` (shrunk persistence), `persistence`, `climatology` and `zero`, the skill `1 - score(model) / score(baseline)` against each baseline, and which forecast has the lowest of each score.
- `runs_left_out`: the runs that the score year leaves too few fitting years for, and why.
- `round`: shrunk persistence on the three folds as `folds` scores it, with the table's digest and the harness code's digest.
- `per_year` and `table`: the table's per-year summary for each variant up to the score year, and its fetch windows and region.
