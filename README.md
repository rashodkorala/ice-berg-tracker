# Iceberg Observatory

Every spring, icebergs calved off Greenland's glaciers drift south on the Labrador Current into "iceberg alley", the stretch of ocean between Labrador, Newfoundland and the Grand Banks.
Iceberg Observatory surveys them week by week, from space.

**Live:** [iceberg-tracker-web.onrender.com](https://iceberg-tracker-web.onrender.com)

The data are synthetic aperture radar (SAR) iceberg detections from Sentinel-1 and the RADARSAT Constellation, published by the Copernicus Marine Service.
Radar sees through cloud and polar night, so detection works year-round.

## What it does

- **Front page:** a survey poster of Iceberg Alley, the coast from Hopedale to Torbay, with this week's detections on an OpenStreetMap chart and an observation computed from them: how many, how far south, and the nearest to a town.
  The chart's coastline and distance rings come from `apps/api/scripts/build_alley_chart.py`.
- **Map** (`/map`): every iceberg Sentinel-1 IW detected in the latest daily scan, sized by its radar footprint.
  It opens on the coast of Newfoundland and Labrador, with a button to show the whole survey, and its header gives both counts.
- **Berg card and 3D size view:** click a berg for a specimen card with its International Ice Patrol size class, length, area, date, satellite and nearest town.
  The 3D plate draws a rough berg with ink outlines beside a 300 m container ship: its length is the radar's, its width matches the radar's area, and its height is the middle of the size class, so the plate is labelled illustrative.
- **Weekly report** (`/dashboard`): how many bergs off the coast and in the whole survey, which size classes, and how far north, for the latest scan.
- **Community photos:** visitors can attach a photo to a berg, stored in S3-compatible storage.
- **Iceberg or ship classifier:** a small CNN that looks at a 75 by 75 pixel radar chip and says which one it is, with a [write-up page](https://iceberg-tracker-web.onrender.com/classify) on how far to trust it.
  It does not classify the bergs on the map: Copernicus gives points, not images.

## How it works

```
Copernicus Marine (Sentinel-1 IW, Sentinel-1 EW and RADARSAT mosaics)
        │  GitHub Action, daily at 16:17 and 23:17 UTC
        ▼
seed: for each daily scan not stored yet, oldest first: download → read shapefiles
      → drop ship-like detections → drop detections on land → drop fixed targets
      → name → tag feed → upsert with its scan dates → register the scan
        │
        ▼
MongoDB Atlas (free tier) ──► FastAPI (Render) ──► Next.js + React-Leaflet + three.js (Render)
```

1. Copernicus publishes three iceberg detection feeds: Sentinel-1 IW, Sentinel-1 EW and the RADARSAT Constellation (RCM).
   Each publishes a mosaic every day, holding the latest look at each area over the last 7 days (IW) or about 4 days (EW and RCM).
   A scan is everything one feed published with a window ending on one UTC date.
   Each run of the seed stores every scan of the last `SCAN_LOOKBACK_DAYS` dates (default 7) that it has not stored yet, one at a time, oldest first.
   A file not published yet is no error: a later run stores it while its date is in the window.
2. Each detection is a point with position, area, length and radar backscatter.
   Detections within 2 km of a ship's AIS position are dropped, since they are most likely the ship.
3. Detections on land are dropped too: Copernicus reports some islands and rocks as icebergs.
   A detection goes if its point lies on or inside an OpenStreetMap land polygon.
4. So are detections at fixed targets: rocks, shoals and structures that the land polygons miss.
   The targets are listed in `apps/api/app/data/fixed_targets.json`, and a detection of any feed within 150 m of one goes.
5. Detections have no IDs, so each gets a name from its date and position, such as `NA-20261203-59.7349N-43.9336W`.
   A detection repeats unchanged in each day's mosaic until a newer pass replaces it, so it is stored once, with the first and last scan that listed it.
   Re-running the seed changes nothing.
6. Every detection is stored with the feed that saw it: `iw`, `ew` or `rcm`.
7. The map shows only the newest fully stored IW scan; all of 2026 stays in the database for analysis.
   The feeds overlap, so one berg can appear in two or three of them, a little apart.
   Until detections of the same berg are merged across feeds, showing more than one would draw some bergs twice.
8. The website's server downloads the latest scan from the API once and shares it between the front page, the map and the weekly report for 5 minutes (`SCAN_CACHE_SECONDS` in `apps/web/src/lib/api.ts`).
   A failed or non-OK answer is never kept, so when the API is down the pages say so as soon as the 5 minutes are up.
   The front page also preloads the map page with its scan, which the browser keeps for up to 5 minutes.
   So after a new scan is stored a visitor can see the previous one for up to 10 minutes.

## Build notes

The interesting parts were not the map but the data underneath it.

### Replacing a data source that disappeared

The tracker originally read the Norwegian Meteorological Institute's (met.no) iceberg API, which was removed and started returning "product does not exist".
Copernicus Marine publishes the same Sentinel-1 detections as product [SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007](https://doi.org/10.48670/moi-00129).
Before switching, I checked that the two really were the same data: for the week ending 2026-04-25, all 2,673 met.no detections matched a Copernicus detection exactly.

The old code also fell back to synthetic sample data whenever a fetch failed, so a broken source could look like a working one.
That fallback is gone: the seed now fails loudly and writes nothing when the login is missing, and a scan that fails to download is never shown.

### Bergs overwriting each other

Names were first built from coordinates rounded to 2 decimals (about 1 km).
In one week, 306 of 2,673 detections shared a name and timestamp with a neighbour and silently overwrote it.
Rounding to 4 decimals (about 10 m) brought that to zero in both sample weeks, and to 235 across all 221,000 detections of 2026.

### Seeding a full year on a free tier

Backfilling all of 2026 (221,024 detections) failed twice before it worked:

- Atlas closed the connection on a single 221,000-operation bulk write.
  Writes now go in batches of 5,000.
- Summer scans hold over 13,000 detections, and comparing every pair across weeks needed 8.2 GB of memory.
  Doing it in blocks of 512 rows cut that to 0.6 GB with identical output.

### One copy of each detection

As the first seeds stored it, the year took 237 MB of Atlas's 512 MB free tier: 167 MB of documents and 69 MB of indexes.
Two more Copernicus feeds would add about 1.8 times as many rows, so the store had to shrink first.
Two parts of it did no work:

- Copernicus detections carry no identity, so every detection was also its own record in an `icebergs` collection, at 65 MB of data and 34 MB of indexes.
  The API now builds each iceberg from its detection in `observations`, the only store.
- Each detection kept a copy of its own fields in `raw_data`, 216 of its 463 bytes.
  Nothing read it.

A one-off migration, `pnpm --filter api slim-database`, removes both from a database seeded before the change.

### Islands reported as icebergs

Some "icebergs" on the map sat in the same place week after week.
Checked against OpenStreetMap's land polygons, 2,432 of the 221,024 detections of 2026 (1.1%) lie on land, and 81% of those repeat at the same spot for three weeks or more.
Spot checks on satellite imagery showed islands and rocks.

- **Which coastline.** The GSHHG shoreline put a detection on land where satellite imagery shows open water, so the filter uses OpenStreetMap.
- **No buffer.** Dropping everything within 100 m of land would remove about 4,400 more detections, and some of them are real bergs grounded near the coast.
  The test is exact: a detection goes only if its point is on or inside a land polygon.
- **No simplification.** Simplifying the coastline by about 6 m changed 61 answers, so the polygons keep every vertex.
- **Reading only what a scan needs.** The 538,106 polygons north of 40N take 363 MB.
  They are stored by 1-degree tile, and the seed reads only the tiles around a scan's detections: about a tenth of the file for one week, and 0.6 seconds for all 221,024 detections of 2026.

Older seeds stored those detections, so `pnpm --filter api drop-land-detections` counts them and `--apply` removes them.

### Rocks the land polygons miss

With land dropped, some "icebergs" still sat in the same place all year: unmapped rocks and skerries, shoals and structures.
In a year of Sentinel-1 IW detections (225,449), they show a signature no berg does.
The radar places them within about 25 m (RMS) of one point on 10 to 29 separate days, spread over 6 to 12 months.
A drifting berg never repeats like that, and a berg grounded or frozen into landfast ice stays put for a few months, not half a year.

The rule, in `apps/api/app/data/fixed_targets.py`:

1. IW detections within 75 m of each other, directly or through a chain of others, form a site.
2. A site is a fixed target when its detections lie within 45 m (RMS) of their mean position, on at least 10 different UTC dates, with at least 180 days from the first to the last.
3. It must also hold at least 15% of all IW detections within 1 km of its centre.
   In crowded water, such as a glacier front, chance repeats of different bergs can chain into a tight site.
   A share within 1 km, rather than "nothing else nearby", still lets two rocks 200 m apart both count.
4. Any detection, of any feed, within 150 m of a listed target is dropped.

- **IW alone lists a target.** It is the feed with the whole history in the database and the finest positions.
  EW and RADARSAT detections near a target are dropped all the same.
- **A committed list, not a live query.** Once the seed drops a target's detections, the database no longer holds the evidence that listed it.
  So the targets live in `apps/api/app/data/fixed_targets.json`, reviewed like code, and the builder only ever adds to it.
- **What it catches.** On the production history the rule lists 235 targets: 22 on the coast of Labrador and Newfoundland, and 213 mostly on Greenland's outer coast, with a few at Svalbard.
  They hold 4,854 of the 241,937 stored detections (2.0%): 4,590 IW, 119 EW and 145 RADARSAT.
- **What is not checked.** No target was compared with a chart or an image.
  The list rests on the radar's repeat positions alone, so "rock" is the likely reading, not a confirmed one.

Older seeds stored those detections, so `pnpm --filter api drop-fixed-target-detections` counts them and `--apply` removes them and recounts the stored scans.

### Every daily pass, never a half-written map

The seed first stored one mosaic per feed a week, so six of every seven daily passes were thrown away and the map was up to a week old.
Storing every daily mosaic as it is would repeat most detections several times, because a detection stays in each day's mosaic until a newer pass replaces it or it ages out.
Across 7 consecutive daily files of EW and of RCM (6,335 and 4,971 distinct detections), no detection left the files and came back, so the days that listed one always form one unbroken run.

So each detection is stored once, with `first_scan_date` and `last_scan_date`: the first and last daily scan that listed it.
The seed widens that interval with MongoDB's `$min` and `$max`, so neither the order scans are stored in nor storing one twice makes a difference.
Every pass is kept, and the detections of any stored scan can be rebuilt: those of its feed whose interval contains its date.

A small `scans` collection registers each scan once all of its detections are written, and the API lists the newest registered scan.
While a newer scan is half written, its new detections have a later first date and stay hidden, and the detections it shares with the current scan still contain the current scan's date.
So the map never shows a half-written scan, and a scan that fails partway is simply stored again by the next run.

### Removing a feature because the data could not support it

The first version linked detections week to week by nearest neighbour and drew dashed "drift paths".
To test whether those links meant anything, I shuffled one week's positions within 1-degree cells, keeping density but destroying identity, and re-ran the linker.
It linked 47% of real detections and 49% of shuffled ones.
Icebergs are dense enough that a neighbour within 30 nautical miles almost always exists, so the paths were chance pairings, not the same berg seen twice.

So the drift paths were removed.
The map now shows only what the satellite saw, and each detection is its own record.

### Switching production without an empty map

The production switch was rehearsed on a copy of the live database first:

1. Back up the live data to an archive database and check the counts match.
2. Seed the new data next to the old records.
   The map switches to the new scan immediately, because the old records have no scan week.
3. Delete the old records, after a dry run whose counts matched the backup exactly.

The live map was never empty during the switch.

### Teaching a CNN to tell icebergs from ships

On radar, an iceberg and a ship are both a bright speck.
The classifier is a 4-block CNN trained in PyTorch on the 1,604 labelled chips of the Statoil/C-CORE Kaggle challenge (HH and HV bands, 75 by 75 pixels each).
Every score comes from 5-fold cross-validation, so each chip is scored by a model that never trained on it:

| Model | Log loss | Accuracy |
| --- | --- | --- |
| Always guess the iceberg share | 0.691 | 53.1% |
| Logistic regression on 6 numbers per chip | 0.582 | 69.7% |
| CNN with flips, an HH minus HV channel and 8-view averaging | 0.233 ± 0.029 | 90.5 ± 1.4% |

- **A leaky feature was dropped.**
  Each chip also comes with the radar's incidence angle, and all 133 chips with no angle recorded are ships.
  Adding the angle raised accuracy from 70% to 76%, but on chips with a real angle the gain shrank to about 1 point, so most of it was the model noticing the missing value.
- **Only some gains are real.**
  Averaging each prediction over 8 flipped and rotated views lowered the log loss on 9 of 10 folds.
  The other variants differ by less than the spread between folds, and the write-up page says so.
- **Serving it on a small server.**
  The model is exported to ONNX (1.9 MB), with the brightness scaling inside the file so training and serving cannot drift apart, and runs with ONNX Runtime instead of PyTorch.
  The API checks the file's hash against its model card at startup and uses about 160 MB with the model loaded.
- **The training data stays private.**
  The competition rules forbid publishing the chips, so none are in this repo, the tests (they use a generated chip) or the site.

Training code is in [`ml/`](ml/README.md); the build guide is [docs/plans/2026-12-10-classifier.md](docs/plans/2026-12-10-classifier.md).

## What's next

- **Drift forecast:** where each berg is likely to be over the next 7 days, from ocean current and wind forecasts.
  Satellite revisits are too sparse to serve as ground truth, so the plan is to measure a physics model against GPS-tracked icebergs from Carleton's [Iceberg Beacon Track Database](https://wirl.carleton.ca/research/ice/ice-islands/ibtd/) before anything ships.
  See [docs/plans/2026-12-10-drift-forecast.md](docs/plans/2026-12-10-drift-forecast.md).
- **A classifier demo on open data:** cut Sentinel-1 chips, which are free to redistribute, around detections the tracker already has and around ship positions, so visitors can try the classifier and it gets tested on newer radar data.

## Stack

| Part | Technology |
| --- | --- |
| Backend (`apps/api`) | Python, FastAPI, Motor (async MongoDB), pandas, uv |
| Ingest | `copernicusmarine` toolbox, pyshp, Shapely, PyArrow, GitHub Actions |
| Database | MongoDB Atlas (M0 free tier) |
| Frontend (`apps/web`) | Next.js 15, Tailwind, React-Leaflet, three.js, Recharts; Google Sans, Google Sans Code and Big Shoulders (SIL Open Font License, self-hosted). Design rules: [docs/design/field-journal.md](docs/design/field-journal.md) |
| Classifier | PyTorch for training (`ml/`), ONNX Runtime for serving |
| Basemap | Esri World Light Gray Canvas, warmed toward the paper colour |
| Hosting | Render (API and web), Turborepo + pnpm monorepo |

## Run it locally

You need Node.js 20+, pnpm 10+, [uv](https://docs.astral.sh/uv/), a MongoDB Atlas cluster and a free [Copernicus Marine account](https://data.marine.copernicus.eu/register).

```bash
pnpm install
cp .env.example .env            # fill in MONGODB_URI and the Copernicus Marine login
cd apps/api && uv sync --group ingest && cd ../..
```

```bash
pnpm --filter api land-mask     # build the land mask once: downloads 930 MB from OpenStreetMap
pnpm seed                       # store the daily scans of the last SCAN_LOOKBACK_DAYS dates (default 7) not stored yet
pnpm dev                        # API on :8000, web on :3000
```

The seed refuses to run without the land mask, which goes to `apps/api/data/land_mask.parquet` unless `LAND_MASK_PATH` says otherwise.
Pass `--osm-zip <path>` to build it from a `land-polygons-split-4326.zip` you already downloaded.
It also refuses to run without the fixed target list, `apps/api/app/data/fixed_targets.json`, which is committed with the code.

Other commands: `pnpm --filter api test` (offline pytest suite), `pnpm --filter api lint` (Ruff), `pnpm --filter web lint` (ESLint), `pnpm --filter web typecheck`, `pnpm --filter web test` (the proxy's visitor header rules and the scan summary; needs Node.js 22.18+ to run TypeScript directly), `pnpm seed:wipe` (drop and reseed), `pnpm --filter api drop-land-detections` (count stored detections on land; `--apply` removes them), `pnpm --filter api find-fixed-targets` (count the fixed targets the stored IW detections show; `--write` adds new ones to the list), `pnpm --filter api drop-fixed-target-detections` (count stored detections at listed fixed targets; `--apply` removes them and recounts the scans), `pnpm --filter api slim-database`, `pnpm --filter api tag-iw-feed` and `pnpm --filter api replace-scan-week` (one-off migrations, see below).

## Deploy

[`render.yaml`](render.yaml) defines two Render web services: the FastAPI API and the Next.js site, which proxies `/api/*` to the API.
The API only reads MongoDB, so on Render it needs `MONGODB_URI` and nothing from Copernicus.
The site can also run on Vercel with `apps/web` as the project root.

The API rate-limits each visitor's address, but requests through the site's `/api/*` proxy all reach it from the site's own address.
So the site names the visitor in a header and proves it is the site with `API_PROXY_SECRET`, which must be the same value on the API and on every host that runs the site.
The site picks the header it reads the visitor from by host: `CF-Connecting-IP` on Render (which sets `RENDER=true`), where Cloudflare sets it and refuses one a visitor sends, and `X-Forwarded-For` on Vercel (which sets `VERCEL=1` when the project exposes system environment variables), where Vercel overwrites whatever a visitor sends.
On any other host, or a host without the secret, the site names no visitor and the API counts all of that host's visitors as one.

The seed runs twice a day from [`.github/workflows/seed-copernicus.yml`](.github/workflows/seed-copernicus.yml) and needs three repository secrets: `MONGODB_URI`, `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`.
A manual run takes `lookback_days` to backfill further back than `SCAN_LOOKBACK_DAYS`.
Atlas must accept connections from Render and from GitHub Actions runners.
The workflow keeps the land mask in the Actions cache under the key `osm-land-mask-v1`.
When the cache misses, it builds the mask from a fresh OpenStreetMap download first.
To rebuild it from newer OpenStreetMap data, bump the key's version in the workflow.

A database seeded before `observations` became the only store needs the one-off `slim-database` migration.
Deploy the API first, then run the migration: the API before it reads the `icebergs` collection that the migration drops.
[`apps/api/README.md`](apps/api/README.md#one-off-migration-slim-the-database) has the steps.

A database seeded before observations carried a feed needs the one-off `tag-iw-feed` migration, which marks them as IW.
Run it with `--apply` before deploying the API that reads the feed, and once more after.
[`apps/api/README.md`](apps/api/README.md#one-off-migration-tag-stored-observations-as-iw) has the steps.

A database seeded weekly, with a `scan_week` on each observation, needs the one-off `replace-scan-week` migration before the API that lists the newest registered scan goes live.
Phase one fills in the scan dates and the `scans` registry and leaves `scan_week` for the old API; phase two removes `scan_week` once the new API is live.
[`apps/api/README.md`](apps/api/README.md#one-off-migration-replace-scan_week-with-scan-dates) has the steps.

A database seeded before the fixed-target filter still holds detections at fixed targets.
Regenerate and review the list, merge it, then remove those detections with `drop-fixed-target-detections`.
[`apps/api/README.md`](apps/api/README.md#fixed-targets) has the steps.

Photo uploads (`POST /api/icebergs/{name}/photos`) need an S3-compatible bucket: set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `S3_BUCKET` on the API, plus `S3_ENDPOINT_URL` and `S3_PUBLIC_BASE_URL` for R2 or a CDN.
Without them, uploads return `503` and the site runs radar-only.

## Data and credits

Generated using E.U. Copernicus Marine Service Information; <https://doi.org/10.48670/moi-00129>.
Datasets `cmems_sat-si_arc_berg-point_nrt_iw_d` (Sentinel-1 IW), `cmems_sat-si_arc_berg-point_nrt_ew_d` (Sentinel-1 EW) and `cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr` (RADARSAT Constellation): SAR iceberg detections over the Arctic and NW Atlantic.
Land polygons © OpenStreetMap contributors, available under the [Open Database License](https://opendatacommons.org/licenses/odbl/), from [osmdata.openstreetmap.de](https://osmdata.openstreetmap.de/data/land-polygons.html).
Basemap tiles © Esri, with data from Esri, HERE, Garmin and © OpenStreetMap contributors.
Iceberg size classes from the International Ice Patrol ([Iceberg Formation](https://www.navcen.uscg.gov/sites/default/files/pdf/iip/Iceberg_Formation.pdf), U.S. Coast Guard Navigation Center).

Built by Rashod in Newfoundland ([rashodkorala.com](https://www.rashodkorala.com) · [hello@rashodkorala.com](mailto:hello@rashodkorala.com) · [@rashodkorala](https://github.com/rashodkorala)).
Site code is MIT-licensed.
