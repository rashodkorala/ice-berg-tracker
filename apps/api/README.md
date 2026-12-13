# apps/api: Iceberg Tracker backend

FastAPI + MongoDB (Atlas), seeded weekly with iceberg detections from Copernicus Marine.

## Setup

```bash
uv sync --group ingest   # the ingest group is only needed to run the seed
cp ../../.env.example ../../.env   # fill MONGODB_URI and the Copernicus Marine login
pnpm --filter api land-mask        # build the land mask the seed needs (downloads 930 MB once)
```

The seed drops every detection whose point lies on land in OpenStreetMap's land polygons, and refuses to run without the land mask.
The mask goes to `data/land_mask.parquet` unless `LAND_MASK_PATH` names another file.

## Commands

| Command | Description |
|---|---|
| `pnpm --filter api dev` | Start FastAPI with hot-reload on :8000 |
| `pnpm --filter api seed` | Fetch the last `ICEBERG_WEEKS` weekly Copernicus Marine scans into MongoDB |
| `pnpm --filter api land-mask` | Build the land mask from OpenStreetMap; `--osm-zip <path>` reuses a downloaded `land-polygons-split-4326.zip` |
| `pnpm --filter api drop-land-detections` | Count stored detections on land; `--apply` deletes them |
| `pnpm --filter api slim-database` | One-off migration: report what older seeds stored that the API no longer keeps; `--apply` removes it |
| `pnpm --filter api test` | Run pytest suite (offline) |
| `pnpm --filter api lint` | Ruff check |

## Endpoints

- `GET /health`: liveness probe
- `GET /health/ready`: readiness probe, reports whether MongoDB is reachable
- `GET /api/icebergs`: icebergs from the latest weekly scan, newest first, each with its latest observation
- `GET /api/icebergs/{name}`: one iceberg, from its newest observation
- `GET /api/icebergs/{name}/observations`: every observation of one iceberg
- `GET /api/icebergs/{name}/photos`: community photos of one iceberg
- `POST /api/icebergs/{name}/photos`: upload a photo (needs S3 settings, otherwise `503`)

## Storage

`observations` is the only store of detections.
Copernicus detections carry no identity, so the API serves each stored detection as an iceberg named by its `iceberg_name`, with status `tracked`.
The seed upserts each detection on (`iceberg_name`, `observed_at`), so running it again over the same weeks changes nothing.

At startup the API runs `ensure_indexes` in the background.
It creates `uniq_name_observed` and `idx_scan_week` on `observations` and `idx_berg_created` on `iceberg_photos`, and never drops an index.

## One-off migration: slim the database

Databases seeded before `observations` became the only store still hold an `icebergs` collection, a `raw_data` field on every observation, and a `geo_location` index.
The API no longer reads any of them.
`slim-database` removes them from the database that `MONGODB_DB` names.

Run the steps in this order:

1. Deploy the API that serves icebergs from `observations`, and wait until it is live.
   The API before it reads `icebergs`, so dropping that collection first empties the map.
2. Run `pnpm --filter api slim-database`.
   It prints the work left and the database's size (data plus indexes, from `dbstats`) and changes nothing.
3. Run `pnpm --filter api slim-database --apply`.
   It removes `raw_data` 5,000 observations at a time, drops the `geo_location` index, drops `icebergs`, and prints the size again.

`--apply` refuses to run until `observations` has the `idx_scan_week` index, which the new API creates at startup.
Each step reads what the database holds, so running the migration again finishes a run that stopped partway.
Once the migration is done, it reports that nothing is left to do.
After the migration, the old API shows an empty map, so do not roll the API back past this change.
