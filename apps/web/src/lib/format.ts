// Dates are shown in UTC, the time zone of the scan weeks and of the dates inside berg names.
// In a browser west of Greenwich, a local date would put a Saturday scan on the Friday.
const DATE_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

const TIME_FORMAT = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

function parseDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "12 Dec 2026", in UTC. */
export function formatDate(iso: string | null | undefined): string {
  const d = parseDate(iso);
  return d ? DATE_FORMAT.format(d) : "Unknown";
}

/** "12 Dec 2026, 08:54 UTC". */
export function formatDateTime(iso: string | null | undefined): string {
  const d = parseDate(iso);
  return d ? `${DATE_FORMAT.format(d)}, ${TIME_FORMAT.format(d)} UTC` : "Unknown";
}

// 1 sq nm = 1,852² m² = 3,429,904 m²
const SQ_M_PER_SQ_NM = 1852 * 1852;

const COUNT_FORMAT = new Intl.NumberFormat("en-GB");

/** "2,112": the same grouping on the server and in every browser. */
export function formatCount(n: number): string {
  return COUNT_FORMAT.format(n);
}

/** Footprint area: m² to the nearest 100 below 0.1 km², km² above. */
export function formatArea(sqnm: number | null | undefined): string {
  if (sqnm == null || Number.isNaN(sqnm)) return "Not measured";
  const sqm = sqnm * SQ_M_PER_SQ_NM;
  if (sqm >= 100_000) return `${(sqm / 1_000_000).toFixed(2)} km²`;
  return `${formatCount(Math.max(100, Math.round(sqm / 100) * 100))} m²`;
}

/** Returns age in whole days, or null if the date is invalid. */
export function ageInDays(iso: string | null | undefined): number | null {
  const d = parseDate(iso);
  if (!d) return null;
  return Math.floor((Date.now() - d.getTime()) / (1000 * 60 * 60 * 24));
}

/**
 * Returns a human-readable warning string if the observation is stale,
 * or null if it is recent enough not to warrant a warning.
 *
 * Thresholds:
 *  - SAR scans are weekly → warn after 30 days; escalate after 365 days
 */
export function dataStaleWarning(
  iso: string | null | undefined,
): { level: "warn" | "danger"; text: string } | null {
  const days = ageInDays(iso);
  if (days === null) return null;
  if (days > 365) {
    const years = (days / 365).toFixed(1);
    return { level: "danger", text: `Seen ${years} years ago. This iceberg may no longer exist.` };
  }
  if (days > 30) {
    return { level: "warn", text: `Seen ${days} days ago` };
  }
  return null;
}

/** Pretty-print the raw source identifier. */
export function formatSource(source: string | null | undefined): string {
  if (!source) return "Unknown";
  // "metno" marks the same Copernicus detections, stored before met.no's API was removed.
  if (source === "copernicus" || source === "metno") return "Copernicus Marine (Sentinel-1 SAR)";
  return source;
}

export function formatLatLon(lat: number, lon: number): string {
  const lat_s = `${Math.abs(lat).toFixed(2)}°${lat >= 0 ? "N" : "S"}`;
  const lon_s = `${Math.abs(lon).toFixed(2)}°${lon >= 0 ? "E" : "W"}`;
  return `${lat_s}, ${lon_s}`;
}
