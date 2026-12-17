# Iceberg density forecast for Newfoundland and Labrador

Status: built and verified; the improvement round is over and its result did not hold on 2026.
Branch: `f/density-forecast`.
This is option C of `2026-12-10-drift-forecast.md`, scoped to Newfoundland and Labrador by the owner on 2026-12-16.

## Goal

Forecast how many icebergs each box of ocean off Newfoundland and Labrador will hold next week.
This stage is the offline model: data, training, honest scoring, and a command that prints next week's forecast.
Serving it from the API and drawing it on the site is a later stage and is out of scope here.

## Why counts and not tracks

Measured on 2026-12-16 on raw Sentinel-1 IW detections, April to June 2026, in this region:

- A known fixed rock was reported on 33% of the passes that imaged it (464 of 1,386 looks, 53 rocks).
- The same rock's reported length changed by a median factor of 1.32 between looks, and two random bergs differ by 1.82.
- The same water was imaged again after a median of 5.0 days, the nearest neighbour was a median of 4.0 km away, and drift is about 8 km a day.
- 75% of detections had two or more candidates within 15 km a day of drift at the next look, and 6% had exactly one.

So detections cannot be linked into per-berg tracks, and a count per box per look is the quantity the data supports.
Because the radar misses most targets on any one look, every count is divided by how much of the box was imaged.

## Data

Source: Copernicus Marine product `SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007`, dataset `cmems_sat-si_arc_berg-point_nrt_iw_d` (Sentinel-1 IW points).
One zip a day, stored under `YYYY/MM/` of its window end, named `iceberg_point_iw_mosaic_<start>-<end>.zip`.
Each zip holds a point shapefile of detections and a `satcov_poly_...` shapefile with one polygon per radar frame.
A detection's `RECDAT` equals its frame's `date_time`.
A file is a mosaic of the latest look at each area, so frames from different passes never overlap inside one file, and a frame is most complete in the first file that carries it.
Checked on 2026-12-16: daily files exist for May of every year from 2020 to 2026 (28 to 31 files each).
Checked on 2026-12-16 on all 31 files of May 2020 and May 2026: both years carry the same 17 point fields and the same 3 coverage fields.
The reported sizes are not on one scale across years.
The median reported length of all May detections in the region was 204, 201, 202 and 202 m in 2020 to 2023, then 87, 86 and 89 m in 2024 to 2026, and the smallest reported area went from about 420 m² to 641 m².
A step that sharp between two years, flat on both sides, is a change in the product and not in the icebergs.
The step is on 30 November 2023: the file ending 29 November has a median length of 155 m and a smallest area of 413 m², and the file ending 30 November has 70 m and 641 m², over the whole feed.
The Copernicus Marine roadmap entry for this product dated November 2023 says the detection system now removes ships with AIS tracks and removes sea-ice floes near the ice edge with its Automated Sea Ice Products (https://marine.copernicus.eu/user-corner/product-roadmap/transition-information?text=SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007).
So 2020 to 2023 files still hold ships and ice-edge floes that 2024 to 2026 files do not.
The entry says nothing about how length is measured; the finer length values and larger files from that date are our observation.
The November 2024 entry widens the point feeds to more of the Arctic and says their technical specification is unchanged.
The May detection counts did not step with it (5,458, 4,103, 6,910, 5,628, then 5,898, 9,903, 8,438), so counts are the safer quantity and no feature uses length or area.
`ais_chk` is `NA` on every May 2020 detection and on 2.5% of May 2026 detections.

Fetch window: 1 February to 31 August, 2020 to 2026.
The server has no files for February 2020, so 2020 runs from March and the window is 48 months.
Region: 43°N to 61°N, 66°W to 45°W, without the cells whose south edge is at or north of 57°N and whose west edge is at or east of 55°W.
That corner is south-west Greenland's coastal ice, which the owner put out of scope.
The fetch still extracts the whole box; the table leaves the corner's cells out.
From the improvement round on, the region also leaves out the cells whose west edge is at or west of 61°W and whose south edge is at or south of 49.5°N, which is all water south of 50°N and west of 60°W: the western Gulf of St. Lawrence and the Scotian Shelf west of 60°W.
Icebergs do not reach that water, it is not Newfoundland and Labrador's coast, and its 2025 and 2026 detections are probably fishing boats.
That is 84 cells; the region has 592.
The Gulf east of 60°W, the Strait of Belle Isle, all of Newfoundland's coast and the eastern Scotian Shelf stay in.
A month is about 500 MB of zips in 2026, so the fetch extracts the region and deletes the zips.

The login is `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`, taken from the environment and otherwise from the repo-root `.env`, which the fetch reads itself.
`uv run --env-file` cannot be used: uv fails to parse that file and prints one of its values in the warning.
Never print or log them.

## Data shapes

All data lives under `ml/data/forecast/`, which git ignores.

Extracted month, written by the fetch, one pair of files per fetched month:

- `extracted/iw_YYYYMM_detections.parquet`: one row per detection in the region, de-duplicated on (`observed_at`, `lat`, `lon`).
  Columns: `observed_at` (UTC), `lat`, `lon`, `length_m` (`IA_BLN`), `area_m2` (`BRGARE`), `sig_hh`, `sig_hv`, `ib_score`, `icedist_km`, `ais_km` (float, null for `NA`), `sat`.
- `extracted/iw_YYYYMM_frames.parquet`: one row per frame that touches the region, `frame_time` (UTC) and `geometry` (WKB), the union of that frame's polygons over the month's files.
- `extracted/iw_YYYYMM.done`: written last, so a month without it is fetched again.
  It lists the month's source zip names, one per line.

A month's files reach back 7 days, so a month's extract also holds frames and detections imaged late in the month before.

Cell-week table, one row per (`cell`, `iso_year`, `iso_week`):

- `cell`: a box 0.5° of latitude by 1.0° of longitude, identified by its south-west corner.
- `looks`: the sum over passes of the fraction of the cell's area the pass imaged.
- `dots`: detections in the cell from those passes, after the filters below.
- `rate`: `dots / looks`, the bergs seen per full look.
  `rate` is null when `looks < 0.5`, which means "not imaged" and never "no bergs".

A pass is a run of frames with less than 20 minutes between neighbours.

## Rules

Each rule has a test that names its ID.

- F1. Detections with `ais_km` under 2.0 are dropped as ships.
  On the real data this rule drops nothing: 2020 to 2023 carry no ship distances, and from 2024 the smallest `ais_km` in any month is 2.80 km, because Copernicus removes ships within its own limit first.
  It stays as a guard in case a file ever carries a closer ship.
  Years whose files carry no ship distances keep their ships, and the report gives the share of null `ais_km` per year.
- F2. Two detections of one pass within 200 m are one detection.
- F3. A spot is fixed, and all its detections are dropped, when detections lie within 100 m of each other on 4 or more distinct dates in 2 or more different calendar years.
  A berg does not come back to the same 100 m a year later.
- F4. A detection within 150 m of a target listed in `apps/api/app/data/fixed_targets.json` is dropped.
  That list was built from 2026 detections, so it is the one place 2026 touches training rows; it only removes rocks, and rule F3 finds fixed spots without 2026.
- F3 detail: a spot is the 100 m disc around a detection, found from 2020 to 2025 detections only and dropped in every year.
- F5. A frame and its detections are counted once, however many files or months carry them.
  Across month extracts, frames with one `frame_time` are merged and detections with one (`observed_at`, `lat`, `lon`) are one detection.
- F6. A feature of the row for week `t` uses only weeks up to and including `t`.
  The label is the cell's `rate` in week `t + 1`.
  A row exists only when the label is not null.
- F7. Train on 2020 to 2024, pick settings on 2025, score once on 2026.
  Nothing computed from 2026 may reach training or the choice of settings.
  A climatology value used in a row comes only from years other than that row's year and never from 2026 for training rows.
- F8. The model, persistence, climatology and the zero forecast are scored on the same rows: 2026 rows whose `rate` in week `t` is not null.
- F9. If a column the code needs is missing from a file, the fetch stops with an error naming the file and the column.
  If an optional feature column (`icedist_km`) is missing in any year, that feature is left out of every year and the report says so.
- F10. A week is used only when all seven of its days lie inside its year's fetched window: from the window start of the first zip named in that year's `.done` files, or 1 February 00:00 UTC when that is later, to the window end of the last zip named there.
  Passes imaged after that end are only in files that were not fetched.
- F11. A year's fetched months must have no month missing between its first and its last, and a `.done` file must name at least one zip; otherwise the table stops with an error naming the year and the month.
  Days the server has no file for inside a fetched month are allowed, and the cell-weeks they leave unimaged have a null `rate`.

## Features

For the row of cell `c` and week `t`:

- `rate` at `t`, `t - 1`, `t - 2`, and `looks` at `t`.
- Mean `rate` of the 8 neighbouring cells at `t`.
- Mean `rate` of the 3 cells directly north (north-west, north, north-east) at `t` and at `t - 1`, and of the 3 cells directly south at `t`.
  Bergs arrive from the north on the Labrador Current.
- Region mean `rate` at `t`, and the season-to-date region mean up to `t`.
- ISO week number, cell latitude, cell longitude.
- Climatology: the mean `rate` of that cell in weeks `t`, `t + 1` and `t + 2` of other years (rule F7).
- Median `icedist_km` of the cell's detections at `t`, and the share within 10 km of the ice edge (rule F9).

## Model and scoring

Model: scikit-learn `HistGradientBoostingRegressor` with `loss="poisson"`, sample weight `looks` of the label week.
A forecast is capped at the largest label among the rows the model was fitted on, because the log link can run far past anything seen.
Settings are picked on 2025 from a small grid of learning rate, depth and iterations, by mean Poisson deviance, then the model is refit on 2020 to 2025.
For the deviance every forecaster's value is floored at 0.01, since a forecast of exactly 0 has infinite deviance when a berg shows up.

Baselines:

- Persistence: next week equals this week.
- Climatology: the mean `rate` of that cell in the label week and the weeks either side, over 2020 to 2025.
  Where no year imaged the cell in those weeks it is the region's mean for those weeks (274 of the 12,318 scored rows in the main run).
- Zero: no bergs anywhere.

Scores on 2026: mean absolute error, root mean squared error and mean Poisson deviance of `rate`, for all scored rows and for active cells only (cells with 20 or more `dots` in 2020 to 2024), overall and by month.
Skill is `1 - score(model) / score(baseline)`, reported for each of the three scores against each baseline.
No single score is the headline: 81% of 2026 labels in the region are zero, so the zero forecast has the same absolute error as persistence (0.657 against 0.657 in the second run) while being useless, and absolute error alone cannot tell a good forecast from an empty one.
The whole pipeline is also run with detections within 10 km of the ice edge dropped, because 46% of 2026 spring detections sit there and may be ice floes.
A third run uses only the years after the November 2023 detector change: train on 2024, pick settings on 2025, score on 2026, with climatology from 2024 and 2025.
It shows whether the four older years help or hurt, and it is reported next to the main run whatever it shows.
It still draws on 2020 to 2023 in two places, the fixed spots of rule F3 and the set of active cells, so that all three runs score the same rows.

`metrics.json` also holds, per year: weeks used, weeks with any look, total `looks`, total `dots`, mean `rate`, median `length_m`, the share of null `ais_km`, and the share of counted dots from each satellite (`sat`).
Every one of these is counted over the region only.
The detector changed between years, so these numbers show how far a count in one year can be compared with a count in another.

The report states the scores as they are.
A model that does not beat both baselines is reported as not beating them.

## First run, 2026-12-17

The first full run is commit 6cdd68c, and its `metrics.json` is in the history.
It used the whole box, picked settings by absolute error, had no cap and no zero baseline.
On 2026, all rows, the main run scored MAE 0.986 and RMSE 4.33 against persistence at 0.942 and 4.64 and climatology at 1.519 and 5.84.
So it lost to persistence on absolute error by 4.7% and beat it on squared error by 6.5%.

Three things changed after that run, each for a reason that does not depend on wanting a better 2026 score:

- The region: 60% of all counted dots (110,657 of 183,015) sat in the south-west Greenland corner, which is out of scope.
- The scores: the zero baseline and the two extra scores, for the reason given under scoring.
- The cap and the pick by deviance: on a trial split that never touched 2026 (train 2020 to 2023, pick 2024, score 2025), 1% of rows carried half the model's absolute error, with forecasts near 400 where the truth was 37 to 69.

The 2026 scores had been seen when these were decided, so the second run's 2026 scores are not a first look.
No further change to the method is made after the second run's scores.

## Second run, 2026-12-17

The second run is commit c04d996.
An independent check rebuilt the table and every score without the package's code and matched all 136,552 cell-weeks on `dots` and every score to 4 decimals, and found no path from 2026 into training.

2026, main run, all 12,318 scored rows, lower is better:

| Forecast | MAE | RMSE | Poisson deviance |
| --- | --- | --- | --- |
| Model | 0.797 | 3.602 | 1.448 |
| Persistence | 0.657 | 2.839 | 2.170 |
| Climatology | 1.161 | 4.583 | 2.423 |
| Zero | 0.657 | 3.196 | 7.494 |

The model does not beat persistence or the zero forecast on absolute or squared error, in any of the three runs.
Its skill against persistence is -0.21 on MAE and -0.27 on RMSE.
It beats climatology on all three scores, and it beats every baseline on Poisson deviance, by 0.33 against persistence.
Part of the deviance win is that the model never forecasts near zero: persistence floored at 0.2 reaches a deviance of 1.63.
The model forecasts too high on average, 0.820 against a mean label of 0.657, and above 0.1 on 37% of the rows whose label is zero.
The top 1% of rows carry 86% of its squared error; the largest misses are week 26 on the Labrador coast, 56 to 59°N, with forecasts of 110 to 120 where the labels were 2 to 19.
The cap never changed a forecast: the largest 2026 forecast was 120 against a cap of 369.
The run on the years after the detector change scores about the same as the main run, so the four older years neither help nor hurt much.

So the pipeline works and is scored honestly, and the model is not yet more useful than "next week equals this week".

What the check found in the data, none of it acted on in this stage:

- Sentinel-1D first appears on 2026-04-17 and carries 63% of the counted 2026 dots.
  In 854 cell-weeks with one full pass of each, 1D reported a mean of 3.86 dots against 1.91 for Sentinel-1C.
  So a 2026 `rate` depends on which satellite imaged the cell, and 2026 is not the same quantity the model was trained on.
- In the south-western Gulf of St. Lawrence (cells at or west of 61°W and at or south of 49.5°N) there are 0 dots in 2020 to 2023 and about 2,000 a year in 2025 and 2026, in April to June, around Chaleur Bay and the Magdalen Islands.
  They are smaller and weaker than other detections and are probably fishing boats without AIS.
  They carry 14% of the model's 2026 error and removing them changes no ranking.
- 2021 is a real near-empty year in the region (1,183 dots): every month is complete and the same files hold 26,866 detections off Greenland.

Open to the owner, as changes of method for a next stage: forecasting the change from this week instead of the level, a blend with persistence, a per-satellite correction, and a filter for the Gulf.

## Improvement round, 2026-12-17

The owner asked for the model to be improved after the second run.
The complaint: on squared error, the score that fits a forecast of the expected count, the model loses to persistence (skill -0.27 on 2026).

2026 has now been scored twice, so it cannot choose anything.
Every choice in this round is made on earlier years, and 2026 is scored once at the end, by the lead, for the one method the round ends on.

### The harness

- Three folds, each scoring one year with a model fitted on all earlier years: 2023 from 2020 to 2022, 2024 from 2020 to 2023, 2025 from 2020 to 2024.
  A climatology value in a fold comes only from that fold's fitting years.
- The harness refuses any year after 2025, in fitting or in scoring.
- One command prints, per fold and as the mean over folds, the row count and MAE, RMSE and Poisson deviance of the candidate, persistence, climatology and zero, and the candidate's skill against each.
- The metric is the mean over the three folds of RMSE skill against persistence. Higher is better.
- The gate: the candidate's deviance is below persistence's in every fold, and `ruff` and `pytest` pass.
- An attempt is kept only when the metric rises by 0.01 or more and by at least twice its paired noise, and RMSE skill rises in at least two of the three folds, with the gate green. Otherwise it is reverted in full.
  The paired noise is the standard deviation of the difference in the metric between the attempt and the method it is compared with, over 2,000 resamples of the scored weeks within each fold, the same resamples for both.
- A candidate is a whole procedure. Any setting it has (a weight, a threshold, a model setting) is chosen inside each fold from that fold's fitting years only, never from the scored year, so a fold's score is an out-of-sample score of the procedure.
  Only the choice between procedures is made on the folds, which makes the final fold metric somewhat optimistic; 2026 is the only year not used to choose between procedures.
  It is still not a fully clean check: the region cut and the list of hypotheses were made after 2026 had been scored twice.
- Every run records the table's digest and a hash of the harness code.
- The target is a metric of +0.05 or more, positive in at least two folds. The round does not stop before 8 attempts are logged, and it stops when the listed hypotheses and their sensible combinations are used up, whether or not the target is met.
- Every attempt is one row in `ml/data/forecast/hillclimb/decision.tsv`: id, hypothesis, change, before, after, delta, per-fold values, tests, verdict, note.

Before any attempt, the harness must reproduce the complaint: the second run's method must lose to persistence on RMSE on these folds.
If it does not, the loss is special to 2026, the round stops there, and that is reported.

### Phase A result

The harness is `python -m iceberg_forecast.folds --candidate <name>`.
The second run's method, moved to the folds, has RMSE skill against persistence of +0.178 on 2023, -0.012 on 2024 and -0.187 on 2025: a mean of -0.007.
So the complaint reproduces in the two years after the detector change and not in 2023, and on the mean the model and persistence are level.
The resampled standard deviation of that mean is 0.052, and 1% of rows carry 74% to 94% of the squared error, which is why the keep rule above asks for twice the paired noise.
On the mean of the folds all four forecasters are within 4% of each other on RMSE (model 7.17, persistence 7.32, climatology 7.14, zero 7.40), so the round starts from a tie, not from a model that is clearly behind.
The round goes ahead because the loss is real in the years that look like 2026.

Two paths from later years into the folds are known and accepted: rule F3 finds fixed spots from 2020 to 2025 and drops them in every year, and rule F4's list was built from 2026 detections.
Both only remove rocks and neither carries a label or a score.

### Hypotheses, in order

1. Shrunk persistence, `a × persistence + (1 - a) × climatology`, as a forecaster with no model: weekly counts are noisy, so pulling this week's count toward the cell's usual value should cut the big misses.
   Whatever happens to it as a candidate, it joins the baselines.
2. A blend of the model with persistence, `w × model + (1 - w) × persistence`: the model's largest errors are far from this week's count.
3. Forecast the change from this week instead of the level, clipped at zero: most of next week is this week, and the model should spend its capacity on the difference.
4. Stronger regularisation (larger leaves, an L2 penalty, fewer iterations): 1% of rows carry 86% of the squared error, which is what a few small leaves with extreme values produce under a log link.
5. Fit on a square-root or log scale with squared error and transform back: the label's long tail dominates the fit.
6. Fewer features: region-wide means carry the year's level, which differs between detector eras.

### Attempts 0 to 8

Mean RMSE skill against persistence over the folds, with the skill in 2023, 2024 and 2025:

| Attempt | Metric | 2023 | 2024 | 2025 | Verdict |
| --- | --- | --- | --- | --- | --- |
| 0. Second run's model | -0.007 | +0.178 | -0.012 | -0.187 | start |
| 1. Shrunk persistence | +0.107 | +0.194 | +0.089 | +0.036 | not kept as a candidate by 0.0002; joins the baselines |
| 2. Model blended with persistence | +0.086 | +0.178 | +0.038 | +0.042 | reverted |
| 3. Forecast the change | +0.095 | +0.164 | +0.103 | +0.019 | reverted, deviance gate failed in 2025 |
| 4. Stronger regularisation | +0.031 | +0.231 | +0.032 | -0.172 | reverted |
| 5. Square-root scale | +0.083 | +0.206 | +0.169 | -0.125 | kept over the second run's model |
| 6. Square-root scale, no region means | +0.076 | +0.204 | +0.177 | -0.155 | reverted |
| 7. Square-root model mixed with shrunk persistence | +0.085 | +0.208 | +0.162 | -0.115 | reverted |
| 8. Square-root scale with regularisation | +0.064 | +0.192 | +0.193 | -0.193 | reverted |

No model beats shrunk persistence: the best model, attempt 5, is 0.023 below it with a paired noise of 0.041, and it loses to persistence in 2025.
Two forecasters are above persistence in all three folds with the gate passed, shrunk persistence and the blend of attempt 2, and shrunk persistence has the higher metric.
Its weight `a` is the least-squares weight over the fitting years, clipped to 0 to 1, with each year's climatology taken from the other years; the folds chose 0.41, 0.34 and 0.30, and the fit on 2020 to 2025 gives 0.471 for all detections, 0.443 without ice-edge detections and 0.659 for 2024 and 2025 alone.
An independent check rebuilt every fold number and weight without the package's code and matched them exactly, and found no path from a scored year or from 2026 into a fit or a choice.
Two keep decisions (attempts 1 and 5) sat within 0.002 of the threshold and depend on the resampling seed; neither changes which forecaster is highest.

### Attempts 9 on

The listed hypotheses are not used up, so the round continues before 2026 is scored, each attempt compared with shrunk persistence under the same keep rule:

9. Shrink by how well this week was seen, `a = looks / (looks + k)` with `k` chosen from the fitting years: a rate from a small part of one pass is noisier than a rate from several full passes.
10. The square-root model mixed with shrunk persistence, the mixing weight chosen leaving one fitting year out at a time: attempt 7 chose its weight on one year and it swung between 0.54 and 0.96.
11. A log scale in place of the square root (the other half of hypothesis 5).
12. One combination of whatever attempts 9 to 11 keep.

The round ends after these.
If none is kept, shrunk persistence with the weights above is what is scored on 2026.

### End of the round

Each of attempts 9 to 11 was compared with shrunk persistence (+0.107):

| Attempt | Metric | 2023 | 2024 | 2025 | Paired noise | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 9. Shrink by `looks` | +0.101 | +0.189 | +0.081 | +0.033 | 0.004 | reverted, lower in all three folds |
| 10. Square-root model mixed with shrunk persistence, weight left one year out | +0.100 | +0.210 | +0.171 | -0.082 | 0.034 | reverted |
| 11. Log scale | +0.077 | +0.200 | +0.164 | -0.133 | 0.043 | reverted |

Nothing was kept, so there is no attempt 12.
The round ends on shrunk persistence, with weights 0.471 (all detections), 0.443 (no ice-edge detections) and 0.659 (2024 and 2025 alone), on harness 231d1546162781e1 and table a495e38924e99886.
Every model with learned features that passed the gate lost 2025, the year most like 2026, unless it was blended with persistence (attempt 2).
Shrunk persistence, its `looks` variant of attempt 9 and the blend of attempt 2 are the forecasters above persistence in all three folds with the gate passed, and shrunk persistence has the highest metric of them.
On the mean of the folds it has RMSE 6.43 against 7.32 for persistence, 7.14 for climatology and 7.40 for zero, and Poisson deviance 3.84 against 6.24, 5.58 and 16.17.
On absolute error it is 1.254 against 1.328 for persistence and 1.226 for zero: it beats persistence in 2023 only and loses to it by 2% to 3% in 2024 and 2025.
This section was committed before 2026 was scored.

### 2026, scored once

The lead ran `train` and `predict` once at commit 31bf0e8, after the section above was committed.
Both exited 0.
2026, main run, all 10,645 scored rows of the region without the Gulf, lower is better:

| Forecast | MAE | RMSE | Poisson deviance |
| --- | --- | --- | --- |
| Shrunk persistence | 0.875 | 3.186 | 1.682 |
| Persistence | 0.641 | 2.735 | 2.190 |
| Climatology | 1.237 | 4.799 | 2.493 |
| Zero | 0.648 | 3.138 | 7.341 |

The round's result did not hold.
Shrunk persistence loses to persistence on squared error in 2026, with RMSE skill -0.165, where the folds gave +0.107 on the mean and at least +0.036 in each.
It also loses on absolute error, skill -0.367, and it is level with the zero forecast on RMSE (-0.015).
It beats climatology on all three scores and beats every baseline on Poisson deviance, by 0.23 against persistence.
The other two runs read the same way: RMSE skill against persistence is -0.114 without ice-edge detections and -0.250 for the fit on 2024 and 2025 alone.
On active cells the main run's RMSE skill is -0.197.

By month, RMSE of shrunk persistence against persistence: February 1.06 against 0.44, March 1.13 against 0.58, April 1.72 against 1.20, May 2.77 against 2.89, June 5.07 against 5.00, July 5.19 against 3.70, August 1.03 against 1.23.
The loss is where the climatology was furthest from the year: climatology's own RMSE is 1.93 in February against 0.38 for zero, and 8.45 in July against 3.45 for zero.
2026 had bergs later and fewer than the cells' usual weeks (mean `rate` 0.60 against 1.37 in 2025 and 1.45 in 2023), and a forecast that is half climatology was pulled toward bergs that were not there.
In the folds climatology was as good as persistence on squared error (7.14 against 7.32); in 2026 it was far worse (4.80 against 2.73), which no fold showed.

What this stage can and cannot claim:

- The pipeline runs without errors and every number in it has been rebuilt independently.
- No forecaster tried here beats persistence on squared error in every year from 2023 to 2026. Shrunk persistence does in three of the four.
- Shrunk persistence beats persistence on Poisson deviance in all four years.
- No further change is made on the strength of 2026. A next method needs a year that has not been scored, which means the 2027 season.

### After 2026 was scored

Everything in this subsection was made after the 2026 scores were seen, and none of it changed the forecaster.

The second run's model on the same rows.
Scored on the 10,645 rows of today's region with the code and model of commit c04d996, the second run's model has MAE 0.790, RMSE 3.566 and Poisson deviance 1.442.
So against that model shrunk persistence is better on squared error (3.186, RMSE skill against persistence -0.165 where the model had -0.304) and worse on absolute error (0.875) and on deviance (1.682).
The round moved the forecast toward persistence on the score it aimed at and did not reach it.

The satellite sensitivity run, `python -m iceberg_forecast.satellites`, written to `ml/results/forecast/satellite_sensitivity.json`.
A pair is a cell-week that a satellite and Sentinel-1C each imaged in full in one pass.
In 2025 Sentinel-1A counts 0.91 of 1C's dots (95% interval 0.77 to 1.08, 1,150 pairs), so the method does not manufacture a ratio.
In 2026 Sentinel-1D counts 2.13 times 1C's dots (1.85 to 2.48, 2,289 pairs) and Sentinel-1A 2.33 times (1.55 to 3.52, on only 49 pairs in which 1C counted a dot).
The excess is not in small dots or near the ice edge: the ratio is about 2 in every length class and on both sides of 10 km from the ice edge.
It is larger where 1D and 1A image within minutes of each other, 2.61 against 1.64 for 1D alone, and those passes hold 54% of 1D's counted dots; why is not known.
With 1A's and 1D's dots divided by their ratios, 2026 reads: shrunk persistence MAE 0.736, RMSE 2.691, deviance 1.334; persistence 0.419, 1.692, 1.316; climatology 1.135, 4.589, 2.111; zero 0.397, 1.907, 4.121.
So the satellite mix does not explain the loss: on squared error persistence wins with or without the rescaling, and the rescaling makes shrunk persistence lose by more (RMSE skill -0.59), because it lowers 2026's rates further below the climatology.
The deviance win over persistence is fragile under it: it turns into a tie (-0.014), and stays a win if 1A is left unscaled or 1D is scaled by its alone-pass ratio.

The forecast after the season's end.
The table's last 2026 week is week 35 and the forecast is for week 36; only 2020 reaches week 35, so the main run's climatology for that forecast rests on one year, and the run fitted on 2024 and 2025 has none and gives no forecast.

### What ships

The method the round ends on replaces the second run's method in `train` and `predict`: the same procedure the folds ran, fitted on 2020 to 2025.
The choice between procedures is made on the all-detections table only; the runs without ice-edge detections and on the years after the detector change (now 2024 and 2025) use the same procedure and are reported next to the main run.
`train` takes the year to score, so that scoring 2025 from 2020 to 2024 is a full rehearsal of the command on real data before 2026 is scored.
If no model beats shrunk persistence on the metric, shrunk persistence ships, and the report says so.
Rule F7 changes accordingly: settings are picked on the three folds, and nothing computed from 2026 may reach fitting or any choice.
Rules F1 to F6 and F8 to F11 stand.

### Absolute error

81% of labels are zero, so the forecast with the lowest absolute error is close to the median, which is zero almost everywhere, and a forecast of the expected count cannot also have the lowest absolute error.
The round tried a second reading of the same forecast for absolute error: values below a threshold shown as zero, with the threshold chosen on each fold's fitting years by MAE.
The chosen thresholds were 107, 103 and 91, which left 5 of the 20,058 fold forecasts above them: the reading was the zero forecast under another name, and in 2025 it was worse on absolute error than the plain forecast (1.316 against 1.184).
So the reading is dropped from the code and the report.
Absolute error is still reported for every forecaster, and the report says plainly where the zero forecast or persistence has the lowest.

### Satellites

Sentinel-1D exists only in 2026, so no earlier year can test a correction for it, and it is not part of the round.
It is a sensitivity run on 2026, made after the 2026 scores and labelled as using 2026 information: each satellite's dots are divided by its ratio to Sentinel-1C, measured on cell-weeks of that year that both imaged in full, and every forecaster is scored again on the rescaled rates.
It shows whether the satellite mix changes the ranking; it does not change what ships.

## Layout

Code in `ml/iceberg_forecast/`, tests in `ml/tests/`, in the existing `ml` uv project.
`ml/iceberg_ml/` and the notebooks are the owner's classifier work and are not touched.

```bash
uv run python -m iceberg_forecast.fetch --years 2020-2026 --months 2-8
uv run python -m iceberg_forecast.table
uv run python -m iceberg_forecast.train
uv run python -m iceberg_forecast.predict
```

- `fetch` is resumable: a month with a `.done` file is skipped.
  A month the server has no files for is named in a warning and gets no `.done` file; any other failure stops the run.
  A frame whose rings enclose no area has no outline and is left out, and the month's log line gives the count of such frames.
- `table` writes the cell-week table.
- `train` writes `ml/results/forecast/metrics.json` (aggregate numbers only) and the fitted model under `ml/data/forecast/`.
- `predict` writes the forecast for the week after the last week in the table.

Done means: `ruff check` is clean, `pytest` passes, the four commands run on the real data without errors, and `metrics.json` holds the 2026 scores for the model and the three baselines.

## Not in this stage

- The API endpoint and the heat map on the site.
- Sentinel-1 EW and RADARSAT, which see only bigger bergs and would need their own rates.
- Currents, wind and sea temperature as features.
