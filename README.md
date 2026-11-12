# Iceberg Tracker

Full-stack tracker for real-world icebergs in the North Atlantic (iceberg alley
between Labrador and the Grand Banks) — positions, sizes, and drift, sourced
from Copernicus Sentinel-1 SAR observations published weekly by the Norwegian
Meteorological Institute.

- **Backend** (`apps/api`): Python + FastAPI, MongoDB (Atlas), pluggable data pipeline
  (met.no North Atlantic · NOAA USNIC Antarctic)
- **Frontend** (`apps/web`): Next.js + Tailwind, React-Leaflet maps, React Three Fiber
  (click a marker → 3D block scaled to inferred length/width/thickness from SAR)
- **Monorepo**: Turborepo + pnpm workspaces

## Prerequisites

- Node.js >= 20 and pnpm >= 10 (`npm i -g pnpm`)
- Python >= 3.11 managed via [`uv`](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- A MongoDB Atlas free-tier cluster (M0) — copy its connection string into `.env`

## Setup

```bash
pnpm install                    # installs workspace JS tooling (turbo)
cp .env.example .env            # fill in MONGODB_URI
cd apps/api && uv sync          # installs Python deps into apps/api/.venv
```

## Running

```bash
pnpm dev                        # starts API (:8000) + web (:3000) in parallel
pnpm --filter api seed          # one-off fetch of the latest satellite pass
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
2. When prompted, set **MONGODB_URI** (Atlas connection string) and **METNO_USER_AGENT** (real contact URL/email per [met.no’s policy](https://api.met.no/weatherapi/iceberg/0.1/documentation)) on the API service.
3. Deploy. The web service gets **API_ORIGIN** from the API’s `RENDER_EXTERNAL_URL` so Next can rewrite `/api/*` to the backend.

**After first deploy**, seed production data from your machine (or a one-off Render shell) using your deployed API’s MongoDB URI:

```bash
MONGODB_URI="your-atlas-uri" pnpm --filter api seed
```

Allow Atlas connections from Render (often `0.0.0.0/0` in Network Access with a strong DB user password). Free web services may spin down after idle; upgrade or accept cold starts.

**Community photos:** To enable anonymous user photo uploads (`POST /api/icebergs/{name}/photos`), provision an **S3-compatible bucket** with public reads for uploaded objects under your prefix (`iceberg-photos/` by default) and scoped `PutObject` for the Render service role or API keys. On the Render **API** service, set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `S3_BUCKET`, and optionally `S3_REGION`, `S3_ENDPOINT_URL`, and `S3_PUBLIC_BASE_URL` (required for R2 or a custom CDN host). Omit these to leave SAR-only mode (`503` on upload). Indexes on MongoDB collection `iceberg_photos` are created automatically on startup.

### Scheduled seed (GitHub Actions)

Workflow [`.github/workflows/seed-metno.yml`](.github/workflows/seed-metno.yml) runs **weekly (Monday 06:00 UTC)** and on **manual dispatch**. Add these **repository secrets** (Settings → Secrets and variables → Actions):

| Secret | Purpose |
|--------|---------|
| `MONGODB_URI` | Same Atlas SRV string as Render / local (URL-encode password if needed). |
| `METNO_USER_AGENT` | Same value as production; met.no requires contact info. |

Allow **GitHub Actions** runner IPs in Atlas, or use network access `0.0.0.0/0` with least-privilege DB user.

## Data sources

The backend dispatches on `DATA_SOURCE` in `.env`:

- `metno` *(default)* — [api.met.no iceberg API](https://api.met.no/weatherapi/iceberg/0.1/documentation).
  GeoJSON weekly updates covering the Arctic and NW Atlantic. Great for
  Newfoundland / Labrador coverage. ~500 bergs per scene.
- `usnic` — NOAA PolarWatch ERDDAP `usnic_weekly_iceberg`. Tracks the giant
  named Antarctic bergs (A23A, A68, etc.). Low volume, big drifters.

Because met.no sightings have no persistent IDs, synthetic names are derived
from the observation date and coordinates (`NA-YYYYMMDD-LAT-LON`), keeping
reseeds idempotent.

**Drift paths:** `GET /api/icebergs/tracks` returns every iceberg with two or
more stored observations, with points ordered in time. The map draws a
polyline for each. For met.no, set `METNO_WEEKS=4` (or similar) in `.env` and
re-seed to build history; for USNIC Antarctic ids, paths accumulate across
reseeds automatically because names are stable.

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

Data © Norwegian Meteorological Institute & Copernicus, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Site code MIT.
