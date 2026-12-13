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
    <div className="border-t-[1.5px] border-char pt-3">
      <dt className="mono-label text-muted">{label}</dt>
      <dd className="mt-2 font-mono text-[28px] font-semibold tabular-nums tracking-[0.02em] text-ink">{value}</dd>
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
        {describeScan(scan)}, the same scan the atlas shows.
      </p>

      <dl className="mt-10 grid grid-cols-1 gap-6 sm:grid-cols-3">
        <Stat label="Icebergs" value={formatCount(icebergs.length)} />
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
        <p className="mt-2 text-[15px] text-muted">The {largest.length} biggest footprints in this scan.</p>
        <div className="mt-5 overflow-x-auto">
          <table className="w-full text-[15px] tabular-nums">
            <thead>
              <tr className="border-b-[1.5px] border-char text-left">
                <th className="mono-label py-3 pr-4 font-normal text-muted">Iceberg</th>
                <th className="mono-label px-4 py-3 text-right font-normal text-muted">Footprint</th>
                <th className="mono-label px-4 py-3 text-right font-normal text-muted">Length</th>
                <th className="mono-label hidden px-4 py-3 font-normal text-muted md:table-cell">Seen</th>
                <th className="mono-label hidden py-3 pl-4 font-normal text-muted lg:table-cell">Position</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {largest.map((berg) => {
                const obs = berg.latest_observation!;
                const size = bergSize(obs);
                return (
                  <tr key={berg.name}>
                    <td className="py-3 pr-4">
                      <div className="font-semibold text-char">{size.sizeClass?.name ?? "Iceberg"}</div>
                      <div className="mono-label mt-1 break-all text-[10px] text-muted">{berg.name}</div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-char">{formatArea(obs.area_sqnm)}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-char">
                      {size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-3 text-muted md:table-cell">
                      {formatDate(obs.observed_at)}
                    </td>
                    <td className="hidden whitespace-nowrap py-3 pl-4 text-muted lg:table-cell">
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
