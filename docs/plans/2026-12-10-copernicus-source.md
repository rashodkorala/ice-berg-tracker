# Switch the iceberg source from met.no to Copernicus Marine

Status: approved by owner on 2026-12-10 ("plan it", then "once you're done with the migration work, ML work").
Branch: `f/copernicus-source`, one PR into `main`.

## Goal

The tracker shows icebergs again, refreshed every week, from a supported source.

met.no removed its iceberg API (every version of `api.met.no/weatherapi/iceberg/` returns "The specified product does not exist").
The newest stored observation is 2026-04-25.

## What the prototypes settled

All prototypes are throwaway scripts in the session scratchpad, not in the repo.

1. **met.no was a wrapper around Copernicus Marine.**
   The Copernicus IW point mosaic `iceberg_point_iw_mosaic_202604180922-202604250917` holds all 2,673 stored observations for that week.
   Time, latitude and longitude match exactly, and length and area match to 1e-9.
   It also holds 306 more detections.
   These were never missing from met.no: at 2-decimal names, two detections from one pass within about 1 km share a key, and the upsert kept only one.
   At 4 decimals (about 11 m) no real April file collides, so names now carry 4 decimals.
2. **Only the IW dataset reaches iceberg alley.**
   For the week ending 2026-04-20, IW reaches 46.4°N with 143 bergs in 40-52°N, 60-44°W.
   EW never goes south of 54.0°N, and RCM stops at 50.7°N.
3. **Files are 7-day rolling mosaics, one new file per day.**
   Example window: `20260418 0922` to `20260425 0917`.
   Picking the file whose window ends on each Saturday reproduces met.no's weekly files.
4. **The official toolbox needs a login.**
   `copernicusmarine get` stops and asks for a username and password.
   Owner chose the toolbox with a free account over the anonymous file server.
5. **USNIC (Antarctic) is unused.**
   The deployed `DATA_SOURCE` is `metno`, every stored record is `metno`, and PolarWatch ERDDAP returned HTTP 502 on 2026-12-10.
6. **Storage is small.**
   Observations average 435 bytes, so a year of IW data (about 150,000 rows) fits well inside the 512 MB Atlas free tier.

## Data shape

One row per detection, the same columns the parser already takes:

| Column | Copernicus field | Conversion |
| --- | --- | --- |
| `observed_at` | `RECDAT` | `%Y-%m-%d %H:%M:%S`, UTC |
| `latitude`, `longitude` | `lat`, `lon` | none |
| `length_nm` | `IA_BLN` (m) | ÷ 1852 |
| `area_sqnm` | `BRGARE` (m²) | ÷ 1852² |
| `width_nm` | none | `None` |
| `iceberg_name` | none | `NA-YYYYMMDD-LL.LLLLN-LL.LLLLW`; the format changed from 2 decimals, so the data step reseeds |
| `source` | none | `"copernicus"` |
| `scan_week` | file window end date | used only for linking |

Drop a row when `ais_chk` is a number below `SHIP_FILTER_KM` (default 2.0 km).

## Commits, in landing order

Each commit builds on the one before it.
Between commits 1 and 2 the seed command fails loudly, which is the planned break.

### 1. Remove dead sources

- [x] Delete `app/data/metno_fetcher.py`, the ERDDAP/USNIC fetcher and `_sample_observations` in `app/data/fetcher.py`.
- [x] Delete the `scripts/backfill_history.py` stub and its `backfill` script.
- [x] Remove `erddapy` and the `METNO_*`, `ERDDAP_*`, `DATA_SOURCE` settings.
- [x] Seed exits non-zero with the error when fetching fails, never writes sample data.
- [x] Check: `pytest`, `ruff check`.

### 2. Copernicus fetcher

- [x] `app/data/copernicus_fetcher.py`: pick the Saturday-ending IW file for each of the last `ICEBERG_WEEKS` weeks, download it with `copernicusmarine.get`, read the shapefile with `pyshp`, map rows per the table above.
- [x] Move the week-to-week linker here and group by `scan_week`, not calendar week.
  Today's calendar-week grouping splits one Saturday-to-Saturday mosaic across two weeks, so bergs inside a single scan get linked to each other.
- [x] `copernicusmarine` and `pyshp` go in a uv dependency group `ingest`, so the Render API build does not install them.
- [x] Tests use a fixture shapefile cut from the real 2026-04-25 file: unit conversion, ship filter, name format, Saturday file choice, linking within one scan never happens.
- [x] Check: `pytest`, `ruff check`.

### 3. Config, deploy and docs

- [x] Settings: `COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD`, `ICEBERG_WEEKS` (default 4), `SHIP_FILTER_KM` (default 2.0).
- [x] Update `.env.example`, `render.yaml`, `turbo.json` `globalEnv`, `README.md`.
- [x] Rename the workflow to `seed-copernicus.yml`: it installs the `ingest` group, needs secrets `MONGODB_URI`, `COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD`, and runs Sundays at 06:00 UTC so Saturday's file exists.

### 4. Web copy and attribution

- [x] Replace met.no wording and links with Copernicus Marine in `layout.tsx`, `page.tsx`, `about/page.tsx`, `format.ts`, `analytics.ts`, the modal, marker and dashboard components.
- [x] Attribution line: "Generated using E.U. Copernicus Marine Service Information", with the product DOI `10.48670/moi-00129`.
- [x] The UI still treats `source === "metno"` as the same SAR data, so records that are not reseeded keep their label.
- [x] Check: `tsc --noEmit`.

## Data step (owner gate)

Wiping the collections deletes data, so it waits for the owner's yes.

1. [ ] Export `icebergs` and `observations` to JSON outside the repo.
2. [ ] Seed into a separate database, `iceberg_tracker_staging`, on the same cluster, and check it in the app.
3. [ ] After the owner's yes: `seed:wipe` into `iceberg_tracker` from 2026-01-01, so every record comes from one source with one linking rule.

## Verification

- **Unit:** the checks listed under each commit.
- **Live:** run `pnpm dev` against `iceberg_tracker_staging`.
  Pass when the map shows bergs, "Last SAR scan" is at most 8 days old, the Newfoundland coast shows bergs for an April week, the about page shows the Copernicus attribution, and the console has no errors.
- **Perf:** time a 4-week seed locally.
  There is no working baseline on `main`, so the bar is absolute: under 5 minutes locally and under 10 minutes for the GitHub Actions job.

## Owner actions

- Create a free account at <https://data.marine.copernicus.eu/register> and put the login in `.env`.
- Add the same login to the GitHub repository secrets, then re-enable the workflow.
  The Render API only reads MongoDB, so Render needs no Copernicus login.

## Not proven until the owner adds credentials

The toolbox download itself.
Everything after the download runs on the real files fetched from the public file server for testing.

## Out of scope

- CARTO basemap tiles now return "API KEY REQUIRED"; this needs its own provider choice.
- `pnpm lint` in `apps/web` has no ESLint config.
- ML work (drift forecast) starts after this lands.
