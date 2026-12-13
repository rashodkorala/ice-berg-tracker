/**
 * Derived metrics for dashboards: pure functions usable on the server.
 */
import { SIZE_CLASSES, nmToMetres, sizeClassForLength } from "@/lib/iceberg-size";
import type { Iceberg } from "@/lib/types";

export type SizeClassRow = { label: string; count: number };

/** How many bergs fall in each International Ice Patrol size class, by their radar length. */
export function computeSizeClasses(icebergs: Iceberg[]): { rows: SizeClassRow[]; shortestM: number | null } {
  const lengths = icebergs
    .map((b) => nmToMetres(b.latest_observation?.length_nm))
    .filter((m): m is number => m != null);
  const rows = SIZE_CLASSES.map((c) => ({ label: c.shortName, count: 0 }));
  for (const m of lengths) {
    const c = sizeClassForLength(m);
    if (c) rows[SIZE_CLASSES.indexOf(c)].count += 1;
  }
  return { rows, shortestM: lengths.length > 0 ? Math.min(...lengths) : null };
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
