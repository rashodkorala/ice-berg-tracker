# Iceberg Tracker

Full-stack tracker for real-world icebergs in the North Atlantic (iceberg alley between Labrador and the Grand Banks): positions, sizes, and drift.
The data are Sentinel-1 SAR iceberg detections from the Copernicus Marine Service, refreshed weekly.

- **Backend** (`apps/api`): Python + FastAPI, MongoDB (Atlas), and a weekly seed from Copernicus Marine
- **Frontend** (`apps/web`): Next.js + Tailwind, React-Leaflet maps, React Three Fiber
  (click a marker → 3D block scaled to inferred length/width/thickness from SAR)
- **Monorepo**: Turborepo + pnpm workspaces

## Prerequisites

- Node.js >= 20 and pnpm >= 10 (`npm i -g pnpm`)
- Python >= 3.11 managed via [`uv`](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- A MongoDB Atlas free-tier cluster (M0) — copy its connection string into `.env`
- A free [Copernicus Marine account](https://data.marine.copernicus.eu/register) for the seed

## Setup

```bash
pnpm install                    # installs workspace JS tooling (turbo)
cp .env.example .env            # fill in MONGODB_URI and the Copernicus Marine login
cd apps/api && uv sync          # installs Python deps into apps/api/.venv
```

## Running

```bash
pnpm dev                        # starts API (:8000) + web (:3000) in parallel
pnpm --filter api seed          # fetch the last ICEBERG_WEEKS weekly scans
pnpm seed:wipe                     # nuke + reseed (recommended; avoids uv/`--` quirks)
```

Verify:

```bash
curl http://localhost:8000/api/icebergs | jq '.count'
open http://localhost:3000
```

## Deploy on Render

The repo includes [`render.yaml`](render.yaml) (Blueprint) with two **Web** services:

1. **iceberg-tracker-api** — FastAPI in `apps/api` (`uv sync` + `uvicorn`, `PYTHON_VERSION` 3.12).
2. **iceberg-tracker-web** — Next.js from the monorepo root (`pnpm install` + `pnpm --filter web build`).

**Setup**

1. In the [Render Dashboard](https://dashboard.render.com), choose **New → Blueprint** and connect this repository.
2. When prompted, set **MONGODB_URI** (Atlas connection string) on the API service.
   The API only reads MongoDB, so it needs no Copernicus Marine login.
3. Deploy. The web service gets **API_ORIGIN** from the API’s `RENDER_EXTERNAL_URL` so Next can rewrite `/api/*` to the backend.

**After first deploy**, seed production data from your machine using your deployed API’s MongoDB URI and your Copernicus Marine login in `.env`:

```bash
MONGODB_URI="your-atlas-uri" pnpm --filter api seed
```

Allow Atlas connections from Render (often `0.0.0.0/0` in Network Access with a strong DB user password). Free web services may spin down after idle; upgrade or accept cold starts.

**Community photos:** To enable anonymous user photo uploads (`POST /api/icebergs/{name}/photos`), provision an **S3-compatible bucket** with public reads for uploaded objects under your prefix (`iceberg-photos/` by default) and scoped `PutObject` for the Render service role or API keys. On the Render **API** service, set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `S3_BUCKET`, and optionally `S3_REGION`, `S3_ENDPOINT_URL`, and `S3_PUBLIC_BASE_URL` (required for R2 or a custom CDN host). Omit these to leave SAR-only mode (`503` on upload). Indexes on MongoDB collection `iceberg_photos` are created automatically on startup.

### Scheduled seed (GitHub Actions)

Workflow [`.github/workflows/seed-copernicus.yml`](.github/workflows/seed-copernicus.yml) runs **weekly (Sunday 06:00 UTC)**, after Saturday's scan is published, and on **manual dispatch**.
Add these **repository secrets** (Settings → Secrets and variables → Actions):

| Secret | Purpose |
|--------|---------|
| `MONGODB_URI` | Same Atlas SRV string as Render / local (URL-encode password if needed). |
| `COPERNICUSMARINE_SERVICE_USERNAME` | Copernicus Marine login. |
| `COPERNICUSMARINE_SERVICE_PASSWORD` | Copernicus Marine password. |

The job fails, and writes nothing, when the login is missing or no weekly scan could be downloaded.

Allow **GitHub Actions** runner IPs in Atlas, or use network access `0.0.0.0/0` with least-privilege DB user.

## Data sources

The seed downloads Copernicus Marine product [SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007](https://doi.org/10.48670/moi-00129), dataset `cmems_sat-si_arc_berg-point_nrt_iw_d`, with the official [`copernicusmarine`](https://pypi.org/project/copernicusmarine/) toolbox.
It holds Sentinel-1 IW SAR iceberg detections over the Arctic and the NW Atlantic, including Newfoundland and Labrador.
Each day the dataset publishes a 7-day rolling mosaic; the seed takes the one whose window ends on each of the last `ICEBERG_WEEKS` Saturdays (default 4).
It drops detections within `SHIP_FILTER_KM` (default 2 km) of a ship's AIS track, since those are most likely the ship.

Detections have no persistent IDs, so synthetic names are derived from the observation date and coordinates (`NA-YYYYMMDD-LAT-LON`), keeping reseeds idempotent.

**Drift paths:** `GET /api/icebergs/tracks` returns every iceberg with two or more stored observations, with points ordered in time.
The map draws a polyline for each.
The seed links each detection to the nearest similar detection in the previous week's scan, within 30 nm, and gives it that berg's name.
Detections inside one weekly scan are never linked to each other.

## Repo layout

```
apps/
  api/     Python FastAPI backend
  web/     Next.js frontend (Phase 2+)
```

See `cozy-singing-hinton.md` for the full implementation plan.

## Author

Built by Rashod ([rashodkorala.com](https://www.rashodkorala.com) ·
[hello@rashodkorala.com](mailto:hello@rashodkorala.com) ·
[@rashodkorala](https://github.com/rashodkorala)) in Newfoundland.

Generated using E.U. Copernicus Marine Service Information; <https://doi.org/10.48670/moi-00129>.
Site code MIT.
