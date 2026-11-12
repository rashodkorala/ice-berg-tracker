import { DashboardCharts } from "@/components/dashboard/DashboardCharts";
import {
  computeDriftSpeedBuckets,
  computeLatitudeBands,
  computeSizeBuckets,
  computeSourceSplit,
  countTrackSegments,
  toKm2,
} from "@/lib/analytics";
import { fetchIcebergs, fetchTracks } from "@/lib/api";
import { formatArea, formatDate } from "@/lib/format";
import type { Iceberg, IcebergTrack } from "@/lib/types";

export const dynamic = "force-dynamic";

function SourceBadge({ name, source }: { name: string; source?: string | null }) {
  const isMetno = source === "metno" || /^NA-\d{8}-/.test(name);
  if (isMetno) {
    return (
      <span className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-widest bg-ocean-light text-ocean-dark">
        SAR · met.no
      </span>
    );
  }
  return (
    <span className="rounded border border-border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-widest text-ink-light">
      USNIC
    </span>
  );
}

export default async function DashboardPage() {
  let icebergs: Iceberg[] = [];
  let tracks: IcebergTrack[] = [];

  try {
    const data = await fetchIcebergs();
    icebergs = data?.icebergs ?? [];
  } catch {
    // render with empty state
  }

  try {
    const tr = await fetchTracks();
    tracks = tr.tracks;
  } catch {
    tracks = [];
  }

  const { buckets: sizeBuckets, totalWithArea } = computeSizeBuckets(icebergs);
  const driftSpeedBuckets = computeDriftSpeedBuckets(tracks);
  const latitudeBands = computeLatitudeBands(icebergs);
  const sourceSplit = computeSourceSplit(icebergs);
  const trackSegments = countTrackSegments(tracks);

  const footprintKmSq = icebergs
    .map((b) => b.latest_observation?.area_sqnm)
    .filter((a): a is number => typeof a === "number" && !Number.isNaN(a))
    .map(toKm2);

  const largestKmSq = footprintKmSq.length === 0 ? null : Math.max(...footprintKmSq);

  const mostRecent = icebergs
    .map((b) => b.latest_observation?.observed_at)
    .filter((t): t is string => !!t)
    .sort()
    .pop();

  const top15 = [...icebergs]
    .filter((b) => b.latest_observation?.area_sqnm != null)
    .sort(
      (a, b) =>
        (b.latest_observation!.area_sqnm ?? 0) - (a.latest_observation!.area_sqnm ?? 0),
    )
    .slice(0, 15);

  return (
    <div className="mx-auto max-w-[1600px] px-6 py-10">
      <div className="eyebrow">Dashboard</div>
      <h1 className="mt-2 font-serif text-4xl text-ink">Analytics</h1>
      <p className="mt-3 max-w-2xl text-ink-light">
        Current season overview — <strong>{icebergs.length.toLocaleString()} </strong>
        iceberg detections plus <strong>{tracks.length.toLocaleString()} </strong>
        multi-point drift paths. Charts use the latest fetch from Mongo (same feed as the map).
      </p>

      <div className="mt-8 grid grid-cols-2 gap-4 md:grid-cols-4">
        {[
          { label: "Total detections", value: icebergs.length.toLocaleString() },
          { label: "Drift tracks", value: tracks.length.toLocaleString() },
          {
            label: "Largest footprint",
            value: largestKmSq != null && largestKmSq > 0 ? `${largestKmSq.toFixed(1)} km²` : "—",
          },
          { label: "Last SAR window", value: formatDate(mostRecent) },
        ].map(({ label, value }) => (
          <div key={label} className="card p-5">
            <div className="eyebrow">{label}</div>
            <div className="mt-1 font-serif text-2xl text-ink">{value}</div>
          </div>
        ))}
      </div>

      <section className="mt-14">
        <h2 className="border-b border-border pb-3 font-serif text-2xl text-ink">Visual breakdown</h2>
        <p className="mt-2 max-w-2xl text-sm text-ink-light">
          Footprints use SAR-derived area buckets. Speeds extrapolate nautical miles travelled between
          consecutive timestamps on drift polylines (weekly gaps included). Latitude bands summarise where
          the current snapshot places ice.
        </p>

        <DashboardCharts
          sizeBuckets={sizeBuckets}
          driftSpeedBuckets={driftSpeedBuckets}
          latitudeBands={latitudeBands}
          sourceSplit={sourceSplit}
          totalWithArea={totalWithArea}
          trackSegments={trackSegments}
        />
      </section>

      <div className="mt-10">
        <h2 className="border-b border-border pb-3 font-serif text-2xl text-ink">Largest icebergs</h2>
        <p className="mt-2 text-sm text-ink-light">Top fifteen by SAR footprint area (km²).</p>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left">
                <th className="eyebrow pb-2 pr-6">Name</th>
                <th className="eyebrow pb-2 pr-6">Area</th>
                <th className="eyebrow pb-2 pr-6">Last observed</th>
                <th className="eyebrow pb-2">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {top15.map((berg) => {
                const obs = berg.latest_observation;
                const km2 = obs?.area_sqnm != null ? toKm2(obs.area_sqnm) : null;
                return (
                  <tr key={berg.name} className="hover:bg-ocean-light/30 transition-colors">
                    <td className="py-2.5 pr-6 font-serif text-ink">{berg.name}</td>
                    <td className="py-2.5 pr-6 text-ink">
                      {km2 != null ? `${km2.toFixed(2)} km²` : formatArea(obs?.area_sqnm ?? null)}
                    </td>
                    <td className="py-2.5 pr-6 text-ink-light">
                      {formatDate(obs?.observed_at ?? null)}
                    </td>
                    <td className="py-2.5">
                      <SourceBadge name={berg.name} source={obs?.source} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
