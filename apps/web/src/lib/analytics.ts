/**
 * Derived metrics for dashboards — pure functions usable on the server.
 */
import type { Iceberg } from "@/lib/types";

export const SQ_NM_TO_KM2 = 3.429904;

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

  // Decades of SAR footprint area: the median detection is a few thousand m².
  const defs: { key: string; label: string; range: string; ok: (a: number) => boolean }[] = [
    { key: "tiny", label: "Tiny", range: "< 1,000 m²", ok: (a) => a < 0.001 },
    { key: "small", label: "Small", range: "1,000–10,000 m²", ok: (a) => a >= 0.001 && a < 0.01 },
    { key: "medium", label: "Medium", range: "10,000–100,000 m²", ok: (a) => a >= 0.01 && a < 0.1 },
    { key: "large", label: "Large", range: "> 100,000 m²", ok: (a) => a >= 0.1 },
  ];

  // Rows go to a client component, so they must not carry the `ok` function.
  const buckets: SizeBucketRow[] = defs.map(({ key, label, range, ok }) => ({
    key,
    label,
    range,
    count: areas.filter(ok).length,
  }));

  return { buckets, totalWithArea };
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
