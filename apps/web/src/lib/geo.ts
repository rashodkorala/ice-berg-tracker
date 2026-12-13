export interface Position {
  lat: number;
  lon: number;
}

const RAD = Math.PI / 180;
const EARTH_RADIUS_KM = 6371;

/** Great-circle distance in km. */
export function distanceKm(a: Position, b: Position): number {
  const h =
    Math.sin(((b.lat - a.lat) * RAD) / 2) ** 2 +
    Math.cos(a.lat * RAD) * Math.cos(b.lat * RAD) * Math.sin(((b.lon - a.lon) * RAD) / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(h));
}
