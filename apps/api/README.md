# apps/api: Iceberg Tracker backend

FastAPI + MongoDB (Atlas), seeded with every daily scan of iceberg detections from Copernicus Marine.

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
| `pnpm --filter api seed` | Store each feed's daily Copernicus Marine scans of the last `SCAN_LOOKBACK_DAYS` dates (default 7) that are not stored yet; `--wipe` drops `observations` and `scans` first |
| `pnpm --filter api land-mask` | Build the land mask from OpenStreetMap; `--osm-zip <path>` reuses a downloaded `land-polygons-split-4326.zip` |
| `pnpm --filter api drop-land-detections` | Count stored detections on land; `--apply` deletes them |
| `pnpm --filter api slim-database` | One-off migration: report what older seeds stored that the API no longer keeps; `--apply` removes it |
| `pnpm --filter api tag-iw-feed` | One-off migration: count observations stored without a feed; `--apply` tags them as IW |
| `pnpm --filter api replace-scan-week` | One-off migration: report what weekly seeds stored that daily scans replace; `--apply` fills in scan dates and the `scans` registry, `--drop-scan-week --apply` then removes `scan_week` |
| `pnpm --filter api test` | Run pytest suite (offline) |
| `pnpm --filter api lint` | Ruff check |

## Data sources

The seed fetches three point-detection datasets of Copernicus Marine product [SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007](https://doi.org/10.48670/moi-00129), the feeds in `FEEDS` in `app/data/copernicus_fetcher.py`:

| Feed | Dataset | Satellite | Mosaic window |
|---|---|---|---|
| `iw` | `cmems_sat-si_arc_berg-point_nrt_iw_d` | Sentinel-1, Interferometric Wide swath | 7 days |
| `ew` | `cmems_sat-si_arc_berg-point_nrt_ew_d` | Sentinel-1, Extra Wide swath | about 4 days |
| `rcm` | `cmems_obs-si_arc_phy_berg-point-mos-rcmln_nrt_l3_P1D_irr` | RADARSAT Constellation | about 4 days |

Each publishes one zipped shapefile a day: a mosaic of the latest look at each area over its window, named `<prefix>_<start YYYYMMDDHHMM>-<end YYYYMMDDHHMM>.zip` and stored under `YYYY/MM/` of the window's end date.
Most files come out on the day their window ends: across the 1,015 files of 2026, 85% of IW and about 95% of EW and RADARSAT were out by 16:00 UTC, and 92 to 96% by 23:00 UTC.
Nearly all the rest came out within 6 days; 7 files came out about 7 weeks late, which only a manual run with a longer `lookback_days` picks up.
A scan is everything one feed published with a window ending on one UTC date: usually one file, and the union of both on the rare date with two.
EW and RCM see only the bigger bergs.

Each run looks over the last `SCAN_LOOKBACK_DAYS` UTC dates, ending today, skips every scan already in `scans`, and stores the rest one at a time, oldest first.
For each scan it downloads the file or files, drops ships and land, writes the detections, and only then registers the scan.
The seed reads the registry and tells the fetcher which scans to get, so `app/data/copernicus_fetcher.py` never touches the database.

Every detection goes through the same ship filter (`SHIP_FILTER_KM`) and land filter, gets the same kind of synthetic name, and is stored with `source` `copernicus` (the provider) and `feed` (`iw`, `ew` or `rcm`).
The seed logs, per file, how many detections it kept and how many it dropped as ships and as land.

The seed exits 0 or 1 by these rules:

- A scan whose file is not out yet, or a date a feed skipped, is logged and left; a later run stores it while its date is in the window.
- A scan with no detections after the filters is registered with `detections: 0` and a warning.
- A run with nothing new to store succeeds and says so.
- A missing Copernicus login or land mask exits 1 before anything is written.
- A failed download, an unreadable file, or a detection outside the land mask leaves that scan unregistered; the seed stores the other scans, then exits 1.
- A feed with no registered scan in the window exits 1 after everything else is written, naming the feed and its newest registered scan.

## Endpoints

- `GET /health`: liveness probe
- `GET /health/ready`: readiness probe, reports whether MongoDB is reachable
- `GET /api/icebergs`: icebergs from the newest registered IW scan, newest first, each with its latest observation, and `scan` naming that scan (`{"feed": "iw", "scan_date": "..."}`, or `null` with an empty list before any scan is registered)
- `GET /api/icebergs/{name}`: one iceberg, from its newest observation
- `GET /api/icebergs/{name}/observations`: every observation of one iceberg
- `GET /api/icebergs/{name}/photos`: community photos of one iceberg
- `POST /api/icebergs/{name}/photos`: upload a photo (needs S3 settings, otherwise `503`)

## Storage

`observations` is the only store of detections.
Copernicus detections carry no identity, so the API serves each stored detection as an iceberg named by its `iceberg_name`, with status `tracked`.
The seed upserts each detection on (`iceberg_name`, `observed_at`).
Two feeds do not share a key in practice: they pass over at different times.

A detection repeats unchanged in each day's mosaic until a newer pass replaces it, and the days that list it always form one unbroken run.
So each observation stores `first_scan_date` and `last_scan_date`, the first and last scan that listed it, both midnight UTC.
The seed sets them with `$min` and `$max`, so the order scans are stored in, and storing one again, change nothing.
The detections of scan (feed F, date D) are the observations of F with `first_scan_date <= D <= last_scan_date`, so any stored scan can be rebuilt.

`scans` registers each fully stored scan: `feed`, `scan_date`, `files` (the mosaic file names), `detections` (stored after the filters) and `ingested_at`.
The seed writes a scan's row only after all its observations, so a row means the scan is complete.
While a newer scan is half written, its new observations start after the registered scan and the ones it shares with it still cover the registered scan's date, so the API keeps listing the registered scan whole.
Scans registered by the `replace-scan-week` migration have no `files` and a null `ingested_at`, which the weekly seed did not record.

Every observation, and every iceberg's latest observation on the wire, carries its `feed`.
`GET /api/icebergs` lists only IW detections, from the newest registered IW scan (`MAP_FEED` in `app/services/iceberg_service.py`).
The feeds overlap, so the same berg can be stored two or three times, a little apart, and listing every feed would draw it more than once.
The map shows the other feeds once detections of one berg are merged across feeds.
Lookups by name (`GET /api/icebergs/{name}` and its observations) serve any feed.

At startup the API runs `ensure_indexes` in the background.
It creates `uniq_name_observed` and `idx_feed_last_scan` (feed, then `last_scan_date`, for the newest scan's detections) on `observations`, `uniq_feed_scan_date` on `scans` and `idx_berg_created` on `iceberg_photos`, and never drops an index.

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

`--apply` refuses to run until `observations` has the `idx_scan_week` index, which the API of that change created at startup.
The API after daily scans no longer creates it and `replace-scan-week` phase two drops it, so run this migration first.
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

## One-off migration: replace `scan_week` with scan dates

A database seeded weekly holds a `scan_week` on each observation and no `scans` registry.
The API after daily scans lists the newest registered scan, so on such a database it would show an empty map.
`replace-scan-week` works on the database that `MONGODB_DB` names, in two phases.

Phase one leaves `scan_week` in place, so the old API keeps serving while it runs.
It creates the new indexes, sets `first_scan_date` and `last_scan_date` to `scan_week` on every observation that has one and no scan dates, 5,000 at a time, and then registers one scan per (feed, `scan_week`) with the count of its observations.
It never overwrites a scan the daily seed has registered.
Observations with neither `scan_week` nor scan dates are counted and left alone.

Phase two unsets `scan_week` everywhere and drops the `idx_scan_week` index.
It refuses while phase one has work left.

Run the steps in this order:

1. Run `pnpm --filter api replace-scan-week`.
   It prints the work left in both phases and changes nothing.
2. Run `pnpm --filter api replace-scan-week --apply`, before merging the change that adds daily scans.
3. Merge, and deploy the API and the site, in either order.
   The new site falls back to the newest detection's date when the API names no scan, and the old site does the same with the new API.
4. Run `pnpm --filter api replace-scan-week --apply` once more, to take in anything the old seed stored between steps 2 and 3.
5. Once the new API is live, run `pnpm --filter api replace-scan-week --drop-scan-week`, then the same with `--apply`.
   The old API reads `scan_week`, so do not roll the API back past this step.

Each run reads what the database holds and checks again afterwards, exiting 1 if work is left, so running it again finishes a run that stopped partway, and once done it reports that nothing is left to do.
