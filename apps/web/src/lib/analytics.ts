/**
 * Derived metrics for dashboards — pure functions usable on the server.
 */
import type { Iceberg, IcebergTrack } from "@/lib/types";

export const SQ_NM_TO_KM2 = 3.429904;

/** Great-circle distance in km (mean Earth sphere). */
export function haversineKm(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const R = 6371;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(bLat - aLat);
  const dLon = toRad(bLon - aLon);
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(aLat)) * Math.cos(toRad(bLat)) * Math.sin(dLon / 2) ** 2;
  const c = 2 * Math.asin(Math.min(1, Math.sqrt(s)));
  return R * c;
}

function nmBetweenPoints(aLat: number, aLon: number, bLat: number, bLon: number): number {
  return haversineKm(aLat, aLon, bLat, bLon) / 1.852;
}

function isMetnoName(name: string, source: string | null | undefined): boolean {
  return source === "metno" || /^NA-\d{8}-/.test(name);
}

export function toKm2(sqnm: number): number {
  return sqnm * SQ_NM_TO_KM2;
}

export type SizeBucketRow = {
  key: string;
  label: string;
  /** Human-readable SAR footprint interval */
  range: string;
  count: number;
};

export function computeSizeBuckets(icebergs: Iceberg[]): {
  buckets: SizeBucketRow[];
  totalWithArea: number;
} {
  const withArea = icebergs.filter((b) => b.latest_observation?.area_sqnm != null);
  const areas = withArea.map((b) => toKm2(b.latest_observation!.area_sqnm!));
  const totalWithArea = areas.length;

  const defs: { key: string; label: string; range: string; ok: (a: number) => boolean }[] = [
    { key: "tiny", label: "Tiny", range: "< 1 km²", ok: (a) => a < 1 },
    { key: "small", label: "Small", range: "1–10 km²", ok: (a) => a >= 1 && a < 10 },
    { key: "medium", label: "Medium", range: "10–100 km²", ok: (a) => a >= 10 && a < 100 },
    { key: "large", label: "Large", range: "> 100 km²", ok: (a) => a >= 100 },
  ];

  const buckets: SizeBucketRow[] = defs.map((d) => ({
    ...d,
    count: areas.filter((a) => d.ok(a)).length,
  }));

  return { buckets, totalWithArea };
}

/** Speed of one track segment as nm/day, or null if degenerate timing. */
function segmentNmDay(prev: IcebergTrack["points"][0], next: IcebergTrack["points"][0]): number | null {
  const t0 = new Date(prev.observed_at).getTime();
  const t1 = new Date(next.observed_at).getTime();
  const dtMs = Math.abs(t1 - t0);
  if (dtMs < 60_000) return null;

  const nm = nmBetweenPoints(prev.latitude, prev.longitude, next.latitude, next.longitude);
  const days = dtMs / (86400 * 1000);
  if (days <= 0) return null;
  const v = nm / days;
  if (!Number.isFinite(v)) return null;
  return v;
}

export type DriftSpeedBucket = { label: string; count: number };

export function computeDriftSpeedBuckets(tracks: IcebergTrack[]): DriftSpeedBucket[] {
  const speeds: number[] = [];
  for (const track of tracks) {
    const pts = track.points;
    for (let i = 1; i < pts.length; i++) {
      const spd = segmentNmDay(pts[i - 1]!, pts[i]!);
      if (spd != null && spd < 250) speeds.push(spd); // discard pathological outliers
    }
  }

  const bins: DriftSpeedBucket[] = [
    { label: "≤ 2 nm/day", count: 0 },
    { label: "2–6 nm/day", count: 0 },
    { label: "6–15 nm/day", count: 0 },
    { label: "> 15 nm/day", count: 0 },
  ];

  for (const v of speeds) {
    if (v <= 2) bins[0].count++;
    else if (v <= 6) bins[1].count++;
    else if (v <= 15) bins[2].count++;
    else bins[3].count++;
  }

  return bins;
}

export type LatitudeBandBucket = { label: string; count: number };

function bandLatitudeLabel(lo: number): string {
  const hi = lo + 5;
  if (lo >= 0) return `${lo}°–${hi}° N`;
  return `${Math.abs(hi)}°–${Math.abs(lo)}° S`;
}

export function computeLatitudeBands(icebergs: Iceberg[]): LatitudeBandBucket[] {
  const counts = new Map<number, number>();

  for (const b of icebergs) {
    const lat = b.latest_observation?.latitude;
    if (typeof lat !== "number" || Number.isNaN(lat)) continue;
    const lo = Math.floor(lat / 5) * 5;
    counts.set(lo, (counts.get(lo) ?? 0) + 1);
  }

  return [...counts.entries()]
    .sort(([a], [c]) => a - c)
    .map(([lo, count]) => ({
      label: bandLatitudeLabel(lo),
      count,
    }));
}

export type SourceDatum = { name: string; value: number };

export function computeSourceSplit(icebergs: Iceberg[]): SourceDatum[] {
  let metno = 0;
  let other = 0;
  for (const b of icebergs) {
    const obs = b.latest_observation;
    const src = obs?.source ?? null;
    if (isMetnoName(b.name, src)) metno++;
    else other++;
  }
  const out: SourceDatum[] = [];
  if (metno > 0) out.push({ name: "met.no SAR", value: metno });
  if (other > 0) out.push({ name: "USNIC / PolarWatch", value: other });
  return out;
}

export function countTrackSegments(tracks: IcebergTrack[]): number {
  return tracks.reduce((sum, t) => sum + Math.max(0, t.points.length - 1), 0);
}
