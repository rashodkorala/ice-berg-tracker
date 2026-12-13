import type { Metadata } from "next";
import Link from "next/link";

import { DashboardCharts } from "@/components/dashboard/DashboardCharts";
import { LargestIcebergs } from "@/components/dashboard/LargestIcebergs";
import { StatusMessage } from "@/components/StatusMessage";
import { countOffCoast } from "@/lib/alley";
import { computeLatitudeBands, computeSizeClasses } from "@/lib/analytics";
import { loadIcebergs } from "@/lib/api";
import { formatArea, formatCount, formatDate } from "@/lib/format";
import { describeScan, summarizeScan, type ScanSummary } from "@/lib/scan";
import type { Iceberg } from "@/lib/types";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Weekly report",
};

function largestByArea(icebergs: Iceberg[], n: number): Iceberg[] {
  return icebergs
    .filter((b) => b.latest_observation?.area_sqnm != null)
    .sort((a, b) => b.latest_observation!.area_sqnm! - a.latest_observation!.area_sqnm!)
    .slice(0, n);
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    // The label takes the slack, so the numbers in a row share a baseline however the labels wrap.
    <div className="flex flex-col border-t-[1.5px] border-char pt-3">
      <dt className="mono-label flex-1 text-muted">{label}</dt>
      <dd className="mt-2 font-mono text-[22px] font-semibold sm:text-[28px] tabular-nums tracking-[0.02em] text-ink">{value}</dd>
    </div>
  );
}

export default async function DashboardPage() {
  const result = await loadIcebergs();

  return (
    <div className="w-full px-[18px] pb-16 pt-4 min-[761px]:px-10 min-[761px]:pt-8">
      <h1 className="page-title">Weekly report</h1>

      {result.status === "error" ? (
        <StatusMessage
          title="The numbers could not be loaded"
          action={{ href: "/dashboard", label: "Try again" }}
          detail={result.message}
        >
          The data server did not answer. It sleeps when idle and can take a minute to wake up.
        </StatusMessage>
      ) : result.data.count === 0 ? (
        <StatusMessage title="No icebergs in the latest scan">
          The weekly scan has no detections yet. New scans arrive every Sunday.
        </StatusMessage>
      ) : (
        <Dashboard icebergs={result.data.icebergs} scan={summarizeScan(result.data)} />
      )}
    </div>
  );
}

function Dashboard({ icebergs, scan }: { icebergs: Iceberg[]; scan: ScanSummary }) {
  const { rows: sizeClasses, shortestM } = computeSizeClasses(icebergs);
  const largest = largestByArea(icebergs, 15);

  return (
    <>
      <p className="mt-4 max-w-2xl text-[17px] leading-relaxed text-char">
        {describeScan(scan)}, the same scan the{" "}
        <Link href="/map" className="link">
          map
        </Link>{" "}
        shows.
      </p>

      <dl className="mt-10 grid grid-cols-2 gap-x-6 gap-y-8 lg:grid-cols-4">
        <Stat label="Off Newfoundland and Labrador" value={formatCount(countOffCoast(icebergs))} />
        <Stat label="Whole survey" value={formatCount(scan.count)} />
        <Stat label="Largest footprint" value={formatArea(largest[0]?.latest_observation?.area_sqnm)} />
        {scan.scanEnding ? (
          <Stat label="Scan ending" value={formatDate(scan.scanEnding)} />
        ) : (
          <Stat label="Last seen" value={formatDate(scan.latestSeen)} />
        )}
      </dl>

      <section className="mt-14" aria-labelledby="breakdown-title">
        <h2 id="breakdown-title" className="section-title">
          Size and position
        </h2>
        <p className="mt-2 text-[15px] text-muted">
          {scan.count === 1
            ? "The 1 iceberg in the scan, on the coast or not."
            : `All ${formatCount(scan.count)} icebergs in the scan, not only the coast.`}
        </p>
        <DashboardCharts
          sizeClasses={sizeClasses}
          shortestM={shortestM}
          latitudeBands={computeLatitudeBands(icebergs)}
        />
      </section>

      <section className="mt-14" aria-labelledby="largest-title">
        <h2 id="largest-title" className="section-title">
          Largest icebergs
        </h2>
        <p className="mt-2 text-[15px] text-muted">
          The {largest.length} biggest footprints in this scan. Open one to see its card, then step through the rest.
        </p>
        <LargestIcebergs icebergs={largest} />
      </section>
    </>
  );
}
