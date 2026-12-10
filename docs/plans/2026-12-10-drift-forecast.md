# Iceberg drift forecast: explore

Status: exploring, owner picks an option.
Not started; this follows the Copernicus migration (`f/copernicus-source`).

## The idea

Show where each iceberg detected in the latest weekly scan is likely to be over the next 1 to 7 days, with an honest uncertainty.

## What the prototypes found

All prototypes are throwaway scripts in the session scratchpad.
Data: 15 daily Copernicus IW mosaics, 2026-04-06 to 2026-04-20, downloaded with the toolbox.

1. **Satellite detections cannot be turned into per-berg tracks.**
   Iceberg alley (40-60°N, 65-40°W) got 31 passes in 15 days with a median revisit of 5 days per 1° cell, and 16 detections per pass (median).
   Matching each detection to its nearest neighbour in the previous pass on the Labrador and Newfoundland shelf gave 21 pairs.
   Their headings were less consistent than pairs from randomly placed points (mean resultant length 0.26 vs 0.44).
2. **The production drift paths are chance pairings.**
   The production linker joins 47% of the week ending 2026-04-18 to the week before (327 of 691).
   With that week's positions shuffled inside each 1° cell it joins 49% (337 of 691).
   So the "with drift path" count and the dashed lines on the map do not show real drift, and this was already true with met.no data.
3. **Real per-berg drift exists elsewhere.**
   Carleton's Iceberg Beacon Track Database (IBTD) holds 224 GPS-tracked icebergs and ice islands, 719,045 positions, 1997-2025, Arctic and North Atlantic, CC BY 4.0, DOI 10.21963/13340.
   Download goes through the Polar Data Catalogue; access terms, size and how many tracks pass Labrador are not checked yet.
4. **Forcing data is available with the existing Copernicus login.**
   Currents: `GLOBAL_ANALYSISFORECAST_PHY_001_024`, 1/12°, daily and 6-hourly, 10-day forecast (`cmems_mod_glo_phy-cur_anfc_0.083deg_PT6H-i`).
   Winds: Copernicus `WIND_GLO_PHY_L4_NRT_012_004` is an analysis, not a forecast; a wind forecast needs ECMWF open data (IFS, 0.25°, CC BY 4.0).
   Past years for validation: GLORYS reanalysis currents and ERA5 winds.

## Options

| | What it shows | Truth used to check it | Size | Risk |
| --- | --- | --- | --- | --- |
| **A. Physics forecast** | Each current berg's likely path for 7 days, with a spread from an ensemble | IBTD beacon tracks, replayed with past forcing | Days | Skill depends on unknown berg draft and current model error |
| **B. A plus a learned correction** | Same as A, corrected by a model trained on IBTD (the IDRIFTNET approach: physics prediction plus a neural or tree residual) | IBTD, held-out tracks | 1-2 weeks after A | Only 224 tracks; worth it only if A's errors are systematic |
| **C. Density forecast** | Next week's iceberg density map, as a heat layer for the Grand Banks | Next week's detections, which are plentiful | 1-2 weeks | Answers "how many bergs where", not "where does this berg go" |

## Recommendation

A first, measured against IBTD before anything ships.
The bar: beat persistence (a berg stays where it is) and constant-velocity extrapolation in 1, 3 and 7-day position error on held-out beacon tracks near Labrador.
Go to B only if A's errors line up with something learnable (wind, season, size).
C is the better product if forecasts per berg turn out no better than persistence, because next week's density is something we can check every week.

## Decision for the migration PR

Finding 2 affects what ships now.
Decided by the owner on 2026-12-10: the migration PR removes linking and drift paths (`link_scans`, the tracks endpoint, the dashed lines, the "with drift path" stat and the drift charts).
A path the tracker draws should be a path the berg took; the forecast will show motion with its uncertainty.

## Open before planning A

- IBTD download access and how many tracks fall in 45-60°N, 65-45°W.
- Whether OpenDrift's OpenBerg runs with Copernicus currents and ECMWF winds out of the box.
- Where forecasts run: the weekly GitHub Action (fits a 15-minute timeout only if the ensemble is small) or a separate job.
