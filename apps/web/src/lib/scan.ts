// Relative imports with extensions, so `node --test` can load this module.
import { formatCount, formatDate } from "./format.ts";
import type { IcebergListResponse } from "./types.ts";

export interface ScanSummary {
  count: number;
  /** The date the scan's window ended (ISO), or null when the response names no scan. */
  scanEnding: string | null;
  /** The newest detection in the scan (ISO), for when no scan is named. */
  latestSeen: string | null;
}

function latest(values: (string | null | undefined)[]): string | null {
  return values.reduce<string | null>((max, v) => (v && (!max || v > max) ? v : max), null);
}

export function summarizeScan(response: IcebergListResponse): ScanSummary {
  return {
    count: response.count,
    scanEnding: response.scan?.scan_date ?? null,
    latestSeen: latest(response.icebergs.map((b) => b.latest_observation?.observed_at)),
  };
}

/** "2,112 icebergs in the scan ending 12 Dec 2026". */
export function describeScan({ count, scanEnding, latestSeen }: ScanSummary): string {
  const bergs = `${formatCount(count)} ${count === 1 ? "iceberg" : "icebergs"}`;
  if (scanEnding) return `${bergs} in the scan ending ${formatDate(scanEnding)}`;
  if (latestSeen) return `${bergs}, last seen ${formatDate(latestSeen)}`;
  return bergs;
}
