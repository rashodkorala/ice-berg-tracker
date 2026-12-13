/**
 * Named places the berg card measures from, so a detection reads as somewhere and not only as
 * coordinates. Coastal towns around the waters the feeds cover: Newfoundland and Labrador,
 * Greenland, Baffin Island and Svalbard.
 */
import { distanceKm, type Position } from "./geo";

interface Place extends Position {
  name: string;
}

export const ST_JOHNS: Place = { name: "St. John's", lat: 47.5615, lon: -52.7126 };

const PLACES: Place[] = [
  ST_JOHNS,
  { name: "Twillingate", lat: 49.6833, lon: -54.7667 },
  { name: "St. Anthony", lat: 51.36, lon: -55.5833 },
  { name: "Battle Harbour", lat: 52.2667, lon: -55.5833 },
  { name: "Cartwright", lat: 53.7083, lon: -57.0167 },
  { name: "Hopedale", lat: 55.4572, lon: -60.2089 },
  { name: "Nain", lat: 56.5422, lon: -61.6928 },
  { name: "Qaqortoq", lat: 60.7184, lon: -46.0356 },
  { name: "Paamiut", lat: 61.9940, lon: -49.6678 },
  { name: "Nuuk", lat: 64.1814, lon: -51.6941 },
  { name: "Sisimiut", lat: 66.9395, lon: -53.6735 },
  { name: "Ilulissat", lat: 69.2198, lon: -51.0986 },
  { name: "Uummannaq", lat: 70.6747, lon: -52.1264 },
  { name: "Upernavik", lat: 72.7868, lon: -56.1549 },
  { name: "Qaanaaq", lat: 77.4670, lon: -69.2285 },
  { name: "Tasiilaq", lat: 65.6145, lon: -37.6368 },
  { name: "Ittoqqortoormiit", lat: 70.4853, lon: -21.9666 },
  { name: "Iqaluit", lat: 63.7467, lon: -68.5170 },
  { name: "Qikiqtarjuaq", lat: 67.5558, lon: -64.0253 },
  { name: "Clyde River", lat: 70.4740, lon: -68.5860 },
  { name: "Pond Inlet", lat: 72.6995, lon: -77.9590 },
  { name: "Longyearbyen", lat: 78.2232, lon: 15.6267 },
];

// Past this, "the nearest town" stops meaning anything to a reader.
const NEAREST_PLACE_MAX_KM = 300;

/** The nearest named place within 300 km, or null out at sea. */
export function nearestPlace(at: Position): { name: string; km: number } | null {
  let best: { name: string; km: number } | null = null;
  for (const place of PLACES) {
    const km = distanceKm(at, place);
    if (!best || km < best.km) best = { name: place.name, km };
  }
  return best && best.km <= NEAREST_PLACE_MAX_KM ? best : null;
}

/** "30 km", "2,610 km": to the nearest 10 km from 100 km out. */
export function formatDistance(km: number): string {
  const rounded = km < 100 ? Math.round(km) : Math.round(km / 10) * 10;
  return `${rounded.toLocaleString("en-GB")} km`;
}
