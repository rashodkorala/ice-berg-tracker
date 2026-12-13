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
| `pnpm --filter api seed` | Fetch each feed's last `ICEBERG_WEEKS` weekly Copernicus Marine scans into MongoDB |
| `pnpm --filter api land-mask` | Build the land mask from OpenStreetMap; `--osm-zip <path>` reuses a downloaded `land-polygons-split-4326.zip` |
| `pnpm --filter api drop-land-detections` | Count stored detections on land; `--apply` deletes them |
| `pnpm --filter api slim-database` | One-off migration: report what older seeds stored that the API no longer keeps; `--apply` removes it |
| `pnpm --filter api tag-iw-feed` | One-off migration: count observations stored without a feed; `--apply` tags them as IW |
| `pnpm --filter api test` | Run pytest suite (offline) |
| `pnpm --filter api lint` | Ruff check |

## Data sources

The seed fetches three point-detection datasets of Copernicus Marine product [SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007](https://doi.org/10.48670/moi-00129), the feeds in `FEEDS` in `app/data/copernicus_fetcher.py`:

| Feed | Dataset | Satellite | Mosaic window |
|---|---|---|---|
| `iw` | `cmems_sat-si_arc_berg-point_nrt_iw_d` | Sentinel-1, Interferometric Wide swath | 7 days |
| `ew` | `cmems_sat-si_arc_berg-point_nrt_ew_d` | Sentinel-1, Extra Wide swath | about 4 days |
| `rcm` | `cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr` | RADARSAT Constellation | about 4 days |

Each publishes one zipped shapefile a day: a mosaic of the latest look at each area over its window, stored under `YYYY/MM/` of the window's end date.
For each of the last `ICEBERG_WEEKS` Saturdays, the seed takes each feed's file ending that day.
EW and RCM see only the bigger bergs.

Every detection goes through the same ship filter (`SHIP_FILTER_KM`) and land filter, gets the same kind of synthetic name, and is stored with `source` `copernicus` (the provider) and `feed` (`iw`, `ew` or `rcm`).
The seed logs, per feed and week, how many detections it kept and how many it dropped as ships and as land.

When a feed has no file for one week, the seed warns and skips that week; the next run fetches it again if it has appeared.
When a feed has no file for any of the weeks, the seed still writes the other feeds, then exits 1 naming the missing feed, so the weekly GitHub run shows as failed while the data lands.
When no feed has a file for any week, or the login is missing, the seed exits 1 and writes nothing.

## Endpoints

- `GET /health`: liveness probe
- `GET /health/ready`: readiness probe, reports whether MongoDB is reachable
- `GET /api/icebergs`: icebergs from the latest weekly IW scan, newest first, each with its latest observation
- `GET /api/icebergs/{name}`: one iceberg, from its newest observation
- `GET /api/icebergs/{name}/observations`: every observation of one iceberg
- `GET /api/icebergs/{name}/photos`: community photos of one iceberg
- `POST /api/icebergs/{name}/photos`: upload a photo (needs S3 settings, otherwise `503`)

## Storage

`observations` is the only store of detections.
Copernicus detections carry no identity, so the API serves each stored detection as an iceberg named by its `iceberg_name`, with status `tracked`.
The seed upserts each detection on (`iceberg_name`, `observed_at`), so running it again over the same weeks changes nothing.
Two feeds do not share a key in practice: they pass over at different times.

Every observation, and every iceberg's latest observation on the wire, carries its `feed`.
`GET /api/icebergs` lists only IW detections, from the latest week IW has a scan for (`MAP_FEED` in `app/services/iceberg_service.py`).
The feeds overlap, so the same berg can be stored two or three times, a little apart, and listing every feed would draw it more than once.
The map shows the other feeds once detections of one berg are merged across feeds.
Lookups by name (`GET /api/icebergs/{name}` and its observations) serve any feed.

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

## One-off migration: tag stored observations as IW

Observations stored before the seed fetched EW and RCM have no `feed`.
They all came from the IW feed, the only one fetched then.
The API that reads `feed` fails on an observation without one, while the API and seed before it ignore the field.
`tag-iw-feed` sets `feed` to `iw` on every observation without one, in the database that `MONGODB_DB` names.

Run the steps in this order:

1. Run `pnpm --filter api tag-iw-feed`.
   It prints how many observations have no feed and changes nothing.
2. Run `pnpm --filter api tag-iw-feed --apply`, before merging the change that adds the feeds.
   It tags 5,000 observations at a time, then checks again and exits 1 if any are left.
3. Merge and deploy the API.
4. Run `pnpm --filter api tag-iw-feed --apply` once more, to tag anything the old seed stored between steps 2 and 3.

It reads what the database holds each time, so running it again finishes a run that stopped partway, and once done it reports that nothing is left to do.
