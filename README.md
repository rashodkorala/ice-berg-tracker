# Iceberg Tracker

Every spring, icebergs calved off Greenland's glaciers drift south on the Labrador Current into "iceberg alley", the stretch of ocean between Labrador, Newfoundland and the Grand Banks.
Iceberg Tracker puts them on a map, week by week, from space.

**Live:** [iceberg-tracker-web.onrender.com](https://iceberg-tracker-web.onrender.com)

The data are Sentinel-1 synthetic aperture radar (SAR) iceberg detections from the Copernicus Marine Service.
Radar sees through cloud and polar night, so detection works year-round.

## What it does

- **Map:** every iceberg the satellite detected in the latest weekly scan, sized by its radar footprint.
- **3D size viewer:** click a berg to see a block scaled to its length and width from the radar, with an estimated thickness (radar only sees the surface, so thickness is a labelled guess).
- **Dashboard:** how many bergs, how big, and how far south, for the latest scan.
- **Community photos:** visitors can attach a photo to a berg, stored in S3-compatible storage.
- **Iceberg or ship classifier:** a small CNN that looks at a 75 by 75 pixel radar chip and says which one it is, with a [write-up page](https://iceberg-tracker-web.onrender.com/classify) on how far to trust it.
  It does not classify the bergs on the map: Copernicus gives points, not images.

## How it works

```
Copernicus Marine (Sentinel-1 IW mosaics)
        │  weekly GitHub Action, Sunday 06:00 UTC
        ▼
seed: download Saturday-ending mosaics → read shapefiles → drop ship-like detections → name → upsert
        │
        ▼
MongoDB Atlas (free tier) ──► FastAPI (Render) ──► Next.js + React-Leaflet + React Three Fiber (Render)
```

1. Copernicus publishes a 7-day rolling mosaic of iceberg detections every day.
   The seed takes the ones ending on Saturdays, so weekly scans never overlap.
2. Each detection is a point with position, area, length and radar backscatter.
   Detections within 2 km of a ship's AIS position are dropped, since they are most likely the ship.
3. Detections have no IDs, so each gets a name from its date and position, such as `NA-20261203-59.7349N-43.9336W`.
   Re-running the seed updates the same records instead of duplicating them.
4. The API serves only the newest scan to the map; all of 2026 stays in the database for analysis.

## Build notes

The interesting parts were not the map but the data underneath it.

### Replacing a data source that disappeared

The tracker originally read the Norwegian Meteorological Institute's (met.no) iceberg API, which was removed and started returning "product does not exist".
Copernicus Marine publishes the same Sentinel-1 detections as product [SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007](https://doi.org/10.48670/moi-00129).
Before switching, I checked that the two really were the same data: for the week ending 2026-04-25, all 2,673 met.no detections matched a Copernicus detection exactly.

The old code also fell back to synthetic sample data whenever a fetch failed, so a broken source could look like a working one.
That fallback is gone: the seed now fails loudly and writes nothing when the login is missing or no scan downloads.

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

The full year fits in about 116 MB of Atlas's 512 MB free tier.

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
| Ingest | `copernicusmarine` toolbox, pyshp, GitHub Actions |
| Database | MongoDB Atlas (M0 free tier) |
| Frontend (`apps/web`) | Next.js 15, Tailwind, React-Leaflet, React Three Fiber, Recharts |
| Classifier | PyTorch for training (`ml/`), ONNX Runtime for serving |
| Basemap | Esri World Light Gray Canvas |
| Hosting | Render (API and web), Turborepo + pnpm monorepo |

## Run it locally

You need Node.js 20+, pnpm 10+, [uv](https://docs.astral.sh/uv/), a MongoDB Atlas cluster and a free [Copernicus Marine account](https://data.marine.copernicus.eu/register).

```bash
pnpm install
cp .env.example .env            # fill in MONGODB_URI and the Copernicus Marine login
cd apps/api && uv sync --group ingest && cd ../..
```

```bash
pnpm seed                       # fetch the last ICEBERG_WEEKS weekly scans (default 4)
pnpm dev                        # API on :8000, web on :3000
```

Other commands: `pnpm --filter api test` (offline pytest suite), `pnpm --filter api lint` (Ruff), `pnpm seed:wipe` (drop and reseed).

## Deploy

[`render.yaml`](render.yaml) defines two Render web services: the FastAPI API and the Next.js site, which proxies `/api/*` to the API.
The API only reads MongoDB, so on Render it needs `MONGODB_URI` and nothing from Copernicus.

The weekly seed runs from [`.github/workflows/seed-copernicus.yml`](.github/workflows/seed-copernicus.yml) and needs three repository secrets: `MONGODB_URI`, `COPERNICUSMARINE_SERVICE_USERNAME` and `COPERNICUSMARINE_SERVICE_PASSWORD`.
Atlas must accept connections from Render and from GitHub Actions runners.

Photo uploads (`POST /api/icebergs/{name}/photos`) need an S3-compatible bucket: set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `S3_BUCKET` on the API, plus `S3_ENDPOINT_URL` and `S3_PUBLIC_BASE_URL` for R2 or a CDN.
Without them, uploads return `503` and the site runs radar-only.

## Data and credits

Generated using E.U. Copernicus Marine Service Information; <https://doi.org/10.48670/moi-00129>.
Dataset `cmems_sat-si_arc_berg-point_nrt_iw_d`: Sentinel-1 IW SAR iceberg detections over the Arctic and NW Atlantic.
Basemap tiles © Esri, with data from Esri, HERE, Garmin and © OpenStreetMap contributors.

Built by Rashod in Newfoundland ([rashodkorala.com](https://www.rashodkorala.com) · [hello@rashodkorala.com](mailto:hello@rashodkorala.com) · [@rashodkorala](https://github.com/rashodkorala)).
Site code is MIT-licensed.
