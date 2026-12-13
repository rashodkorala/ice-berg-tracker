import type { Metadata } from "next";
import Link from "next/link";

import { Map } from "@/components/Map";
import { StatusMessage } from "@/components/StatusMessage";
import { loadIcebergs } from "@/lib/api";
import { describeScan, summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Map | Iceberg Tracker",
};

/** Three sample dots, at the radii the map draws for small, middling and large footprints. */
function SizeLegend() {
  return (
    <div className="flex items-center gap-2 whitespace-nowrap text-xs text-ink-light">
      <svg viewBox="0 0 44 16" className="h-4 w-11" aria-hidden="true">
        {[
          { cx: 4, r: 3 },
          { cx: 15, r: 5 },
          { cx: 33, r: 7.5 },
        ].map(({ cx, r }) => (
          <circle key={cx} cx={cx} cy={8} r={r} fill="#1B6B93" fillOpacity={0.45} stroke="#134B66" strokeWidth={1} />
        ))}
      </svg>
      Dot size shows footprint area
    </div>
  );
}

export default async function MapPage() {
  const result = await loadIcebergs();

  return (
    <div className="flex flex-col sm:h-[calc(100dvh-3.5rem)]">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-2 border-b border-border px-4 py-3 sm:px-6">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Iceberg map</h1>
          <p className="text-sm text-ink-light">
            {result.status === "ok"
              ? `${describeScan(summarizeScan(result.data))}, from Sentinel-1 radar. Select a dot to see its size.`
              : "Icebergs detected by Sentinel-1 radar in the latest weekly scan."}
          </p>
        </div>
        <div className="flex items-center gap-5">
          {result.status === "ok" && <SizeLegend />}
          <Link href="/dashboard" className="link hidden text-sm sm:inline">
            Numbers for this scan
          </Link>
        </div>
      </div>

      <section className="relative isolate h-[72dvh] min-h-[420px] w-full sm:h-auto sm:flex-1" aria-label="Map">
        {result.status === "error" ? (
          <StatusMessage
            title="The map data could not be loaded"
            action={{ href: "/map", label: "Try again" }}
            detail={result.message}
          >
            The data server did not answer. It sleeps when idle and can take a minute to wake up.
          </StatusMessage>
        ) : result.data.count === 0 ? (
          <StatusMessage title="No icebergs in the latest scan">
            The weekly scan has no detections to show yet. New scans arrive every Sunday.
          </StatusMessage>
        ) : (
          <Map icebergs={result.data.icebergs} />
        )}
      </section>
    </div>
  );
}
