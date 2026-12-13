import { Map } from "@/components/Map";
import { fetchIcebergs } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Iceberg, IcebergListResponse } from "@/lib/types";

export const dynamic = "force-dynamic";

const SQ_NM_TO_KM2 = 3.429904;

async function loadPage(): Promise<{ data: IcebergListResponse | null; error: string | null }> {
  try {
    return { data: await fetchIcebergs(), error: null };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { data: null, error: message };
  }
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="flex flex-col">
      <span className="small-label">{label}</span>
      <span className="mt-1 font-medium text-2xl text-ink">{value}</span>
      {sub && <span className="mt-0.5 text-xs text-ink-light">{sub}</span>}
    </div>
  );
}

function computeStats(icebergs: Iceberg[]) {
  const withArea = icebergs
    .map((b) => b.latest_observation?.area_sqnm ?? null)
    .filter((a): a is number => a != null);
  const largestSqnm = withArea.length > 0 ? Math.max(...withArea) : null;
  const largestKm2 = largestSqnm != null ? largestSqnm * SQ_NM_TO_KM2 : null;
  const mostRecent = icebergs
    .map((b) => b.latest_observation?.observed_at)
    .filter((t): t is string => !!t)
    .sort()
    .pop();
  return { total: icebergs.length, largestKm2, mostRecent };
}

function SourceBadge() {
  return (
    <span className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-widest bg-ocean-light text-ocean-dark">
      SAR · Copernicus
    </span>
  );
}

export default async function HomePage() {
  const { data, error } = await loadPage();
  const icebergs = data?.icebergs ?? [];
  const stats = computeStats(icebergs);

  return (
    <div className="flex flex-col">
      {/* ── Hero ─────────────────────────────────────────────────────── */}
      <section className="border-b border-border bg-paper">
        <div className="mx-auto max-w-[1600px] px-6 py-10">
          <div className="small-label">Live tracker · North Atlantic · Updated weekly</div>
          <h1 className="mt-2 max-w-3xl font-medium text-4xl leading-tight text-ink md:text-display">
            Iceberg alley, from orbit.
          </h1>
          <p className="mt-4 max-w-2xl text-base text-ink-light md:text-lg">
            Each spring, icebergs calved off Greenland&rsquo;s glaciers drift south on the
            Labrador Current into the transatlantic shipping lanes between Newfoundland and
            the Grand Banks. This tracks them, week by week, from space.
          </p>
          <p className="mt-2 max-w-2xl text-sm text-ink-light">
            Observations are Sentinel-1 SAR iceberg detections from the Copernicus Marine
            Service. Synthetic aperture radar sees through cloud cover and polar night, so
            detection is continuous, year-round.
          </p>

          <div className="mt-8 grid grid-cols-1 gap-6 border-t border-border pt-6 sm:grid-cols-3">
            <Stat label="Bergs in view" value={stats.total.toLocaleString()} sub="current detections" />
            <Stat
              label="Largest"
              value={stats.largestKm2 != null ? `${stats.largestKm2.toFixed(1)} km²` : "—"}
              sub="by SAR footprint"
            />
            <Stat label="Last SAR scan" value={formatDate(stats.mostRecent)} sub="Copernicus Marine, weekly" />
          </div>
        </div>
      </section>

      {/* ── Map ──────────────────────────────────────────────────────── */}
      <section className="relative isolate h-[75vh] min-h-[560px] w-full border-b border-border">
        {error ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 bg-paper px-6 text-center">
            <div className="small-label text-ink-light">Unable to load data</div>
            <p className="max-w-md text-sm text-ink-light">{error}</p>
            <p className="max-w-md text-xs text-ink-light">
              Make sure the backend is running on <code>:8000</code> and that MongoDB is
              reachable. Try <code className="font-mono">pnpm --filter api seed</code>.
            </p>
          </div>
        ) : (
          <div className="relative h-full w-full">
            <Map icebergs={icebergs} />
          </div>
        )}
      </section>

      {/* ── Iceberg cards ────────────────────────────────────────────── */}
      <section className="mx-auto w-full max-w-[1600px] px-6 py-10">
        <div className="flex items-baseline justify-between border-b border-border pb-3">
          <h2 className="font-medium text-2xl text-ink">Active detections</h2>
          <span className="small-label">{icebergs.length.toLocaleString()} icebergs · top 12 by area</span>
        </div>

        {icebergs.length === 0 ? (
          <p className="py-8 text-sm text-ink-light">
            No icebergs in the database yet. Run{" "}
            <code className="font-mono">pnpm --filter api seed</code> to populate.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 pt-6 md:grid-cols-2 lg:grid-cols-3">
            {[...icebergs]
              .sort(
                (a, b) =>
                  (b.latest_observation?.area_sqnm ?? 0) -
                  (a.latest_observation?.area_sqnm ?? 0),
              )
              .slice(0, 12)
              .map((iceberg) => {
                const obs = iceberg.latest_observation;
                const areaKm2 = obs?.area_sqnm != null
                  ? (obs.area_sqnm * SQ_NM_TO_KM2).toFixed(2)
                  : null;

                return (
                  <article key={iceberg.name} className="card p-5">
                    {/* Header row: name + badges */}
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="font-medium text-xl leading-tight text-ink">{iceberg.name}</h3>
                      <div className="shrink-0">
                        <SourceBadge />
                      </div>
                    </div>

                    <dl className="mt-4 space-y-1 text-sm text-ink-light">
                      {areaKm2 && (
                        <div className="flex justify-between">
                          <dt>Area</dt>
                          <dd className="text-ink">{areaKm2} km²</dd>
                        </div>
                      )}
                      <div className="flex justify-between">
                        <dt>Last observed</dt>
                        <dd className="text-ink">
                          {formatDate(obs?.observed_at ?? null)}
                        </dd>
                      </div>
                      {obs?.latitude != null && (
                        <div className="flex justify-between">
                          <dt>Position</dt>
                          <dd className="text-ink">
                            {Math.abs(obs.latitude).toFixed(1)}°{obs.latitude >= 0 ? "N" : "S"},{" "}
                            {Math.abs(obs.longitude).toFixed(1)}°{obs.longitude >= 0 ? "E" : "W"}
                          </dd>
                        </div>
                      )}
                      {iceberg.source_glacier && (
                        <div className="flex justify-between">
                          <dt>Origin</dt>
                          <dd className="text-ink">{iceberg.source_glacier}</dd>
                        </div>
                      )}
                    </dl>
                  </article>
                );
              })}
          </div>
        )}

        <p className="mt-6 text-xs text-ink-light">
          Showing largest 12 by SAR footprint area.{" "}
          <a href="/dashboard" className="underline decoration-border hover:text-ocean-dark">
            View full analytics →
          </a>
        </p>
      </section>
    </div>
  );
}
