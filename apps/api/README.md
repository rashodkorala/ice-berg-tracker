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
| `pnpm --filter api drop-land-detections` | Count stored detections on land; `--apply` deletes them and repoints their icebergs |
| `pnpm --filter api test` | Run pytest suite (offline) |
| `pnpm --filter api lint` | Ruff check |

## Endpoints

- `GET /health`: liveness probe
- `GET /health/ready`: readiness probe, reports whether MongoDB is reachable
- `GET /api/icebergs`: icebergs from the latest weekly scan, each with its latest observation
- `GET /api/icebergs/{name}`: one iceberg
- `GET /api/icebergs/{name}/observations`: every observation of one iceberg
- `GET /api/icebergs/{name}/photos`: community photos of one iceberg
- `POST /api/icebergs/{name}/photos`: upload a photo (needs S3 settings, otherwise `503`)
