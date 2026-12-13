import type { Metadata } from "next";

import { AtlasHeader, MapArea, ReportLink } from "@/components/AtlasHeader";
import { Map } from "@/components/Map";
import { StatusMessage } from "@/components/StatusMessage";
import { countOffCoast } from "@/lib/alley";
import { loadIcebergs } from "@/lib/api";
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

export default async function MapPage() {
  const result = await loadIcebergs();

  return (
    <div className="flex flex-col min-[640px]:h-[calc(100dvh-var(--nav-h))]">
      {result.status === "ok" && result.data.count > 0 ? (
        <Map
          icebergs={result.data.icebergs}
          total={result.data.count}
          summary={describeCoastAndSurvey(countOffCoast(result.data.icebergs), summarizeScan(result.data))}
          legend={<SizeLegend />}
        />
      ) : (
        <>
          <AtlasHeader summary="Icebergs detected by Sentinel-1 radar in the latest weekly scan." actions={<ReportLink />} />
          <MapArea>
            {result.status === "error" ? (
              <StatusMessage
                title="The map data could not be loaded"
                action={{ href: "/map", label: "Try again" }}
                detail={result.message}
              >
                The data server did not answer. It sleeps when idle and can take a minute to wake up.
              </StatusMessage>
            ) : (
              <StatusMessage title="No icebergs in the latest scan">
                The weekly scan has no detections to show yet. New scans arrive every Sunday.
              </StatusMessage>
            )}
          </MapArea>
        </>
      )}
    </div>
  );
}
