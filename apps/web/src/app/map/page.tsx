import type { Metadata } from "next";
import Link from "next/link";

import { AtlasHeader } from "@/components/AtlasHeader";
import { Map } from "@/components/Map";
import { StatusMessage } from "@/components/StatusMessage";
import { loadIcebergs } from "@/lib/api";
import { describeScan, summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Atlas",
};

/** Three sample dots, at the radii the map draws for small, middling and large footprints. */
function SizeLegend() {
  return (
    <div className="mono-label flex items-center gap-2 whitespace-nowrap text-[10px] text-muted">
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

export default async function MapPage() {
  const result = await loadIcebergs();

  return (
    <div className="flex flex-col min-[640px]:h-[calc(100dvh-var(--nav-h))]">
      <AtlasHeader
        summary={
          result.status === "ok"
            ? `${describeScan(summarizeScan(result.data))}, from Sentinel-1 radar. Select a dot to see its size.`
            : "Icebergs detected by Sentinel-1 radar in the latest weekly scan."
        }
        aside={
          <div className="flex items-center gap-6">
            {result.status === "ok" && result.data.count > 0 && <SizeLegend />}
            <Link href="/dashboard" className="mono-label hidden min-h-11 items-center text-ink hover:underline sm:flex">
              This week&rsquo;s report
            </Link>
          </div>
        }
      />

      <section
        className="relative isolate h-[72dvh] min-h-[420px] w-full bg-paper-2 min-[640px]:h-auto min-[640px]:flex-1"
        aria-label="Map"
      >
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
