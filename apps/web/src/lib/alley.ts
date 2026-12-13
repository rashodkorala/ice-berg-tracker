/**
 * The landing page's chart of Iceberg Alley, and what this week's detections on it say.
 *
 * The static geometry comes from apps/api/scripts/build_alley_chart.py. Bergs are projected
 * here, with the projection constants the script wrote into the same asset, so the dots always
 * land on the coastline they were drawn against.
 */
import chart from "./alley-chart.json";
import { distanceKm, type Position } from "./geo";
import type { Iceberg } from "./types";

export type { Position } from "./geo";

type Place = [x: number, y: number, lat: number, lon: number];

export interface AlleyChart {
  projection: { centreLon: number; centreLat: number; earthRadiusKm: number };
  /** Size in km of the drawn frame, centred on the projection's centre. */
  w: number;
  h: number;
  /** The surveyed stretch, in km, centred in the frame: the chart centres on it, and only bergs inside it count. */
  focus: { w: number; h: number };
  /** SVG path of the coastline. */
  land: string;
  /** Distance-from-shore rings, explained by the legend under the scale bar. */
  rings: { km: number; d: string }[];
  places: Record<string, Place>;
  /** The Labrador Current, north to south, as chart points. */
  current: [number, number][];
}

function pair(values: number[]): [number, number] {
  if (values.length !== 2) throw new Error(`alley-chart.json: expected a point, got ${JSON.stringify(values)}`);
  return [values[0], values[1]];
}

// JSON imports type arrays loosely; give the generated asset its tuple shapes once, here.
export const ALLEY: AlleyChart = {
  ...chart,
  places: Object.fromEntries(
    Object.entries(chart.places).map(([name, [x, y, lat, lon]]) => [name, [x, y, lat, lon] as Place]),
  ),
  current: chart.current.map(pair),
};

/** Towns where people go to see icebergs, north to south, as the chart labels them. */
export const TOWNS = ["HOPEDALE", "BATTLE HARBOUR", "ST. ANTHONY", "TWILLINGATE", "BONAVISTA", "TORBAY"] as const;
export type Town = (typeof TOWNS)[number];

export function townPlace(town: Town): Place {
  return ALLEY.places[town];
}

const RAD = Math.PI / 180;

/** Chart coordinates (km from the frame's top-left, y down), or null outside the frame. */
export function projectToChart(lat: number, lon: number): [number, number] | null {
  const { centreLon, centreLat, earthRadiusKm } = ALLEY.projection;
  const dl = (lon - centreLon) * RAD;
  const p = lat * RAD;
  const p0 = centreLat * RAD;
  const cosC = Math.sin(p0) * Math.sin(p) + Math.cos(p0) * Math.cos(p) * Math.cos(dl);
  if (cosC <= -1) return null; // the antipode has no position on this projection
  const k = Math.sqrt(2 / (1 + cosC));
  const x = earthRadiusKm * k * Math.cos(p) * Math.sin(dl) + ALLEY.w / 2;
  const y = ALLEY.h / 2 - earthRadiusKm * k * (Math.cos(p0) * Math.sin(p) - Math.sin(p0) * Math.cos(p) * Math.cos(dl));
  if (x < 0 || x > ALLEY.w || y < 0 || y > ALLEY.h) return null;
  return [x, y];
}

export function positionsOf(icebergs: Iceberg[]): Position[] {
  const out: Position[] = [];
  for (const b of icebergs) {
    const o = b.latest_observation;
    if (o) out.push({ lat: o.latitude, lon: o.longitude });
  }
  return out;
}

/** The focus box in chart coordinates: [left, top, width, height]. */
export const FOCUS_BOX = [
  (ALLEY.w - ALLEY.focus.w) / 2,
  (ALLEY.h - ALLEY.focus.h) / 2,
  ALLEY.focus.w,
  ALLEY.focus.h,
] as const;

/**
 * What the chart is about, in chart coordinates [left, top, right, bottom]: the six towns and the
 * Labrador Current. On wide screens the chart fits this box into the space between the text columns.
 */
export const SUBJECT_BOX = (() => {
  const points = [...TOWNS.map((t) => ALLEY.places[t]), ...ALLEY.current].map(([x, y]) => [x, y]);
  const xs = points.map(([x]) => x);
  const ys = points.map(([, y]) => y);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] as const;
})();

/** Chart coordinates of a position inside the surveyed stretch, or null outside it. */
export function projectToFocus(lat: number, lon: number): [number, number] | null {
  const at = projectToChart(lat, lon);
  if (!at) return null;
  const [left, top, w, h] = FOCUS_BOX;
  const [x, y] = at;
  return x >= left && x <= left + w && y >= top && y <= top + h ? at : null;
}

export function inFocus(positions: Position[]): Position[] {
  return positions.filter((p) => projectToFocus(p.lat, p.lon) !== null);
}

/** How many of these icebergs are off the coast of Newfoundland and Labrador: the count the front page shows. */
export function countOffCoast(icebergs: Iceberg[]): number {
  return inFocus(positionsOf(icebergs)).length;
}

/**
 * What the map's coast view frames, as [[south, west], [north, east]]: the six towns and this week's
 * bergs off the coast (the ones `countOffCoast` counts), so the view shows the subject rather than the
 * whole focus box.
 */
export function coastSubjectBounds(icebergs: Iceberg[]): [[number, number], [number, number]] {
  const points = [
    ...TOWNS.map((t) => {
      const [, , lat, lon] = townPlace(t);
      return { lat, lon };
    }),
    ...inFocus(positionsOf(icebergs)),
  ];
  const lats = points.map((p) => p.lat);
  const lons = points.map((p) => p.lon);
  return [
    [Math.min(...lats), Math.min(...lons)],
    [Math.max(...lats), Math.max(...lons)],
  ];
}

// Latitude of Cape Norman, the northern tip of the island of Newfoundland.
const ISLAND_NORTH_TIP_LAT = 51.65;

export interface NearestTown {
  town: Town;
  km: number;
}

export type Observation =
  | { kind: "empty"; nearestElsewhere: NearestTown | null }
  | {
      kind: "detections";
      count: number;
      southernmostLat: number;
      nearest: NearestTown;
      allNorthOfIsland: boolean;
    };

function nearestTown(positions: Position[]): NearestTown | null {
  let best: NearestTown | null = null;
  for (const p of positions) {
    for (const town of TOWNS) {
      const [, , lat, lon] = townPlace(town);
      const km = distanceKm(p, { lat, lon });
      if (!best || km < best.km) best = { town, km };
    }
  }
  return best;
}

/** What this week's detections on the chart say. `all` is every detection in the survey. */
export function observe(all: Position[]): Observation {
  const here = inFocus(all);
  const nearest = nearestTown(here);
  if (!nearest) return { kind: "empty", nearestElsewhere: nearestTown(all) };
  const southernmostLat = Math.min(...here.map((p) => p.lat));
  return {
    kind: "detections",
    count: here.length,
    southernmostLat,
    nearest,
    allNorthOfIsland: southernmostLat > ISLAND_NORTH_TIP_LAT,
  };
}

const NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];

function sayCount(n: number): string {
  return n < NUMBER_WORDS.length ? NUMBER_WORDS[n] : n.toLocaleString("en-GB");
}

function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** "BATTLE HARBOUR" as "Battle Harbour", "ST. ANTHONY" as "St. Anthony". */
export function townName(town: Town): string {
  return town.toLowerCase().replace(/(^|[ .])\w/g, (c) => c.toUpperCase());
}

export function observationSentence(obs: Observation): string {
  if (obs.kind === "empty") {
    const base = "No icebergs were detected along this coast in the latest survey.";
    if (!obs.nearestElsewhere) return base;
    const { km, town } = obs.nearestElsewhere;
    return `${base} The nearest detection was about ${Math.round(km).toLocaleString("en-GB")} km from ${townName(town)}.`;
  }
  const { count, nearest, allNorthOfIsland } = obs;
  let s = `${capitalise(sayCount(count))} iceberg${count === 1 ? "" : "s"} detected along the coast this week`;
  if (allNorthOfIsland) {
    const which = count === 1 ? "" : count === 2 ? "both of them " : "all of them ";
    s += `, ${which}north of the island of Newfoundland.`;
  } else s += ".";
  return `${s} The nearest to a town is about ${Math.round(nearest.km)} km off ${townName(nearest.town)}.`;
}
