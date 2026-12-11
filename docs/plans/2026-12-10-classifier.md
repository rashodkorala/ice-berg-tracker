# Iceberg or ship? classifier: build guide

Status: planned, Rashod builds it.
This is a route map, not code: what to build, in what order, where it goes in this repo, and how to know each step works.

## Goal

A small CNN, trained on the Statoil/C-CORE chips and served from the API, with a page that explains how accurate it is, what was tried, and what it cannot do.
The competition rules do not allow publishing the training chips, so any interactive demo needs radar chips from an openly licensed source (see the open decisions).

## What it is not

It does not classify the bergs on the map.
Copernicus gives us points (position, size, backscatter numbers), not images, so there is nothing for a CNN to look at.
Running it on live detections would mean downloading Sentinel-1 scenes and cutting chips around each detection: a separate, much larger project.
Say this plainly on the page.

## Before you start (owner steps)

1. **Licence (checked 2026-12-10, rule 7 of the competition rules).**
   7A allows using the data for "academic research and education, and other non-commercial purposes", so training the model for this non-commercial site is allowed.
   7B forbids publishing, redistributing or otherwise making the data available to anyone who has not accepted the rules.
   So none of the competition chips may appear in this public repo or on the site: no data files, no sample chips, no chips in test fixtures, no chip images in the write-up.
   The trained model is derived from the data but is not the data; 7B does not clearly cover it, and 7B also says accepting the rules grants no licence to the data.
   Treat committing the `.onnx` file as your call, made knowingly.
   Rule 8B's ban on sharing code outside Kaggle applied only during the competition, which ended in 2018, so the training code can be public.
2. **Download.** Accept the rules with your Kaggle account, then download `train.json.7z` and `test.json.7z`.
   Keep the data out of git: add its folder to `.gitignore` before the first commit, because rule 7B forbids publishing it.

## The data, and its traps

- `train.json`: one record per chip with `id`, `band_1` (HH), `band_2` (HV), `inc_angle` and `is_iceberg`.
  Each band is a flat list of 5,625 numbers (75 × 75) in decibels, so values are negative.
  Check the class balance yourself before choosing a metric threshold.
- `test.json` has no labels and is padded with machine-generated chips, so it is useless for measuring your model.
  All evaluation comes from cross-validation on `train.json`.
- **`inc_angle` leaks the answer.**
  Some angles are `"na"`, and Kaggle put every one of those in `train.json`.
  Count how many of them are ships: the competition's forums reported nearly all, which would let a model score well just by noticing the missing value.
  Chips with exactly the same angle often come from the same scene, so a random split puts near-duplicates in both train and validation and flatters the score.
  Decide deliberately: either drop the angle, or keep it and split folds by angle (group k-fold) so a scene never sits on both sides.
  Report which you chose; it is a good paragraph for the write-up.

## Steps

Each step ends with a check you can run.

### 1. Load and look

Load `train.json` with pandas, reshape each band to 75 × 75, and plot a handful of icebergs and ships side by side.
**Check:** you can explain one visual difference between the two classes.

### 2. A baseline you must beat

Two baselines, so the CNN's number means something:
- Always predict the class share from training data.
  Its log loss is the floor for "learned nothing".
- Logistic regression on a few hand-made features per chip (for example max and mean of each band, HH minus HV).

**Check:** both baselines have a log loss and an accuracy from 5-fold cross-validation (grouped by angle if you keep it).

### 3. The CNN

Build it in PyTorch.
Things that matter on 1,604 chips:
- Normalise each band with mean and standard deviation from the training folds only.
- Augment with horizontal and vertical flips and 90° rotations; they are physically valid for radar chips.
- Keep it small (three or four conv blocks, dropout), and stop early on validation loss.
- A third input channel such as HH minus HV, or the angle fed in after the conv layers, are things to try and record.

**Check:** 5-fold log loss and accuracy beat the logistic regression.
Keep a table of every variant you tried and its score; it becomes the write-up.

### 4. Export for serving

PyTorch is too large for Render's free 512 MB server.
Export the final model to ONNX and run it with `onnxruntime`.
**Check:** for 20 chips, the ONNX output matches PyTorch to within 1e-5.

### 5. The API endpoint

Where it goes in `apps/api`:
- **Dependencies:** training lives in its own uv project at `ml/` in the repo root, so `torch` never touches the API's lockfile or Render's install.
  The API only gains `onnxruntime` and `numpy` in its main dependencies.
- **Model file:** commit the `.onnx` file (it should be a few MB at most) under something like `apps/api/models/`, and record its validation score and training date next to it.
- **Loading:** load the model once at startup, in the lifespan in `app/main.py`, not on every request.
- **Route:** a new router file next to `app/api/icebergs.py`, included in `app/main.py` the same way (`app.include_router`).
  A contract that works: `POST /api/classify` takes `band_1` and `band_2` (5,625 numbers each) and an optional `inc_angle`, and returns the iceberg probability, the label and a model version.
  Reject wrong lengths with a 422, and rate-limit it with the shared `limiter` from `app/rate_limit.py`, as the photo upload route does.
- **Models:** request and response models in `app/models.py`.
- **No sample chips from the competition data** (rule 7B).

**Check:** `uv run pytest` covers a wrong-length request (422) and a fixed synthetic chip (generated in the test, never a competition chip) whose prediction matches a value saved from the training notebook; `uv run ruff check .` passes.

### 6. The page

Where it goes in `apps/web/src`:
- A new route, `app/classify/page.tsx`.
- A nav link in the `links` array in `components/Navbar.tsx`.
- Fetch functions in `lib/api.ts` and types in `lib/types.ts`, following `fetchIcebergs`.
- The write-up's results as numbers and charts you produce yourself: cross-validation scores, the variants table, a confusion matrix, learning curves.
  No competition chips, not even as images.
- If you build an interactive demo (open decision 3), draw each chip on a `<canvas>`: map decibels to grayscale with a fixed range so chips are comparable, HH and HV side by side.
- The write-up: the baseline and CNN scores, the variants table, the angle decision, and the "what it is not" paragraph.

**Check:** `pnpm typecheck` and `pnpm build` pass, and the page works against the local API on desktop and phone widths.

### 7. Ship

A branch `f/classifier`, a PR into `main`, then a Render deploy.
Update the README's "What's next" once it is live.

## Open decisions

1. **Where inference runs.**
   Recommended: the FastAPI endpoint above, because serving a model from a backend is the point of the exercise.
   The alternative is `onnxruntime-web` in the browser: no server cost and no cold starts, but nothing to show on the backend.
2. **The incidence angle.**
   Use it with grouped folds, or drop it.
   Either is defensible if the write-up says why.
3. **An interactive demo, without competition chips.**
   Decided 2026-12-10: the training chips are never shown; the demo runs on Sentinel-1 chips from Copernicus.
   Order, as planned:
   - Ship the write-up page first, with results only and no demo.
   - Later, cut chips from Copernicus Sentinel-1 scenes, which are free to redistribute, around detections the tracker already has (icebergs) and around AIS ship positions (ships).
     That makes a demo anyone can use and honestly tests whether the model works on newer data; expect a drop in accuracy if the imaging mode or processing differs from the competition chips.
   - An upload box alone is not a demo: visitors have no chips to upload.
