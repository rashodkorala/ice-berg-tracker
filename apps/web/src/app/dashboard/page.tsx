import type { Metadata } from "next";

import { DashboardCharts } from "@/components/dashboard/DashboardCharts";
import { StatusMessage } from "@/components/StatusMessage";
import { computeLatitudeBands, computeSizeClasses } from "@/lib/analytics";
import { loadIcebergs } from "@/lib/api";
import { formatArea, formatCount, formatDate, formatLatLon } from "@/lib/format";
import { bergSize, formatLength } from "@/lib/iceberg-size";
import { describeScan, summarizeScan, type ScanSummary } from "@/lib/scan";
import type { Iceberg } from "@/lib/types";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Dashboard | Iceberg Tracker",
};

function largestByArea(icebergs: Iceberg[], n: number): Iceberg[] {
  return icebergs
    .filter((b) => b.latest_observation?.area_sqnm != null)
    .sort((a, b) => b.latest_observation!.area_sqnm! - a.latest_observation!.area_sqnm!)
    .slice(0, n);
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="card p-5">
      <div className="small-label">{label}</div>
      <div className="mt-1 text-3xl font-semibold tabular-nums tracking-tight text-ink">{value}</div>
    </div>
  );
}

export default async function DashboardPage() {
  const result = await loadIcebergs();

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-10 sm:px-6">
      <h1 className="text-4xl font-semibold tracking-tight text-ink">This week in numbers</h1>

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
      <p className="mt-3 max-w-2xl text-lg text-ink-light">{describeScan(scan)}, the same scan the map shows.</p>

      <div className="mt-8 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Stat label="Icebergs" value={formatCount(icebergs.length)} />
        <Stat label="Largest footprint" value={formatArea(largest[0]?.latest_observation?.area_sqnm)} />
        {scan.scanEnding ? (
          <Stat label="Scan ending" value={formatDate(scan.scanEnding)} />
        ) : (
          <Stat label="Last seen" value={formatDate(scan.latestSeen)} />
        )}
      </div>

      <section className="mt-12" aria-labelledby="breakdown-title">
        <h2 id="breakdown-title" className="text-2xl font-semibold tracking-tight text-ink">
          Size and position
        </h2>
        <DashboardCharts
          sizeClasses={sizeClasses}
          shortestM={shortestM}
          latitudeBands={computeLatitudeBands(icebergs)}
        />
      </section>

      <section className="mt-12" aria-labelledby="largest-title">
        <h2 id="largest-title" className="text-2xl font-semibold tracking-tight text-ink">
          Largest icebergs
        </h2>
        <p className="mt-1 text-sm text-ink-light">The {largest.length} biggest footprints in this scan.</p>
        <div className="card mt-5 overflow-x-auto">
          <table className="w-full text-sm tabular-nums">
            <thead>
              <tr className="border-b border-border text-left">
                <th className="small-label px-4 py-3 font-medium">Iceberg</th>
                <th className="small-label px-4 py-3 text-right font-medium">Footprint</th>
                <th className="small-label px-4 py-3 text-right font-medium">Length</th>
                <th className="small-label hidden px-4 py-3 font-medium md:table-cell">Seen</th>
                <th className="small-label hidden px-4 py-3 font-medium lg:table-cell">Position</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {largest.map((berg) => {
                const obs = berg.latest_observation!;
                const size = bergSize(obs);
                return (
                  <tr key={berg.name}>
                    <td className="px-4 py-3">
                      <div className="font-medium text-ink">{size.sizeClass?.name ?? "Iceberg"}</div>
                      <div className="mt-0.5 break-words font-mono text-xs text-ink-light">{berg.name}</div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-ink">{formatArea(obs.area_sqnm)}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-ink">
                      {size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-3 text-ink-light md:table-cell">
                      {formatDate(obs.observed_at)}
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-3 text-ink-light lg:table-cell">
                      {formatLatLon(obs.latitude, obs.longitude)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
