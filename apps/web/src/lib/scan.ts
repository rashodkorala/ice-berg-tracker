import { formatCount, formatDate } from "@/lib/format";
import type { IcebergListResponse } from "@/lib/types";

export interface ScanSummary {
  count: number;
  /** When the weekly scan ended (ISO), or null if no berg carries a scan week. */
  scanEnding: string | null;
  /** The newest detection in the scan (ISO), for when there is no scan week. */
  latestSeen: string | null;
}

function latest(values: (string | null | undefined)[]): string | null {
  return values.reduce<string | null>((max, v) => (v && (!max || v > max) ? v : max), null);
}

export function summarizeScan(response: IcebergListResponse): ScanSummary {
  const observations = response.icebergs.map((b) => b.latest_observation);
  return {
    count: response.count,
    scanEnding: latest(observations.map((o) => o?.scan_week)),
    latestSeen: latest(observations.map((o) => o?.observed_at)),
  };
}

/** "2,112 icebergs in the scan ending 12 Dec 2026". */
export function describeScan({ count, scanEnding, latestSeen }: ScanSummary): string {
  const bergs = `${formatCount(count)} ${count === 1 ? "iceberg" : "icebergs"}`;
  if (scanEnding) return `${bergs} in the scan ending ${formatDate(scanEnding)}`;
  if (latestSeen) return `${bergs}, last seen ${formatDate(latestSeen)}`;
  return bergs;
}
