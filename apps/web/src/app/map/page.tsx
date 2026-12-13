import type { Metadata } from "next";

import { Map, type MapScan } from "@/components/Map";
import { countOffCoast } from "@/lib/alley";
import { loadIcebergs, type IcebergsResult } from "@/lib/api";
import { formatCount, formatDate } from "@/lib/format";
import { summarizeScan, type ScanSummary } from "@/lib/scan";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Map",
};

/** Three sample dots, at the radii the map draws for small, middling and large footprints. */
function SizeLegend() {
  return (
    <div className="mono-label flex items-center gap-2 whitespace-nowrap text-[11px] text-muted">
      <svg viewBox="0 0 44 16" className="h-4 w-11" aria-hidden="true">
        {[
          { cx: 4, r: 3 },
          { cx: 15, r: 5 },
          { cx: 33, r: 7.5 },
        ].map(({ cx, r }) => (
          <circle key={cx} cx={cx} cy={8} r={r} className="fill-ink/40 stroke-ink" strokeWidth={1} />
        ))}
      </svg>
      Dot size shows footprint area
    </div>
  );
}

/** Both counts from the same scan: the coast the site is about, and everything the survey saw. */
function describeCoastAndSurvey(coast: number, scan: ScanSummary): string {
  const when = scan.scanEnding ? `in the scan ending ${formatDate(scan.scanEnding)}` : "in the latest scan";
  const survey = `${formatCount(scan.count)} across the whole survey, ${when}.`;
  const counts =
    coast === 0
      ? `No icebergs off Newfoundland and Labrador this week, and ${survey}`
      : `${formatCount(coast)} ${coast === 1 ? "iceberg" : "icebergs"} off Newfoundland and Labrador and ${survey}`;
  return `${counts} Select a dot to see its size.`;
}

/** What the map page shows for one scan: the map with its sentence, an empty scan, or why it failed. */
function toMapScan(result: IcebergsResult): MapScan {
  if (result.status === "error") return { status: "error", message: result.message };
  if (result.data.count === 0) return { status: "empty" };
  return {
    status: "ok",
    icebergs: result.data.icebergs,
    total: result.data.count,
    summary: describeCoastAndSurvey(countOffCoast(result.data.icebergs), summarizeScan(result.data)),
  };
}

// Not async: the page's frame, map area included, goes out at once and the scan streams into it, so the
// map area is the same element before and after the scan arrives (the front page's transition lands on it).
export default function MapPage() {
  const scan = loadIcebergs().then(toMapScan);

  return (
    <div className="flex flex-col min-[640px]:h-[calc(100dvh-var(--nav-h))]">
      <Map scan={scan} legend={<SizeLegend />} />
    </div>
  );
}
