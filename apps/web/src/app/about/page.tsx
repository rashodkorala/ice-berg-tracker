export default function AboutPage() {
  return (
    <div className="mx-auto max-w-3xl px-6 py-16">
      <div className="small-label">About</div>
      <h1 className="mt-2 font-medium text-4xl text-ink">Iceberg alley, from orbit.</h1>

      <div className="prose prose-neutral mt-6 space-y-5 text-ink-light">
        <p>
          Every spring, icebergs calved off western Greenland drift south on the
          Labrador Current into the shipping lanes between Newfoundland and the
          Grand Banks — the stretch of ocean known as{" "}
          <em>iceberg alley</em>. This site follows them, week by week, from
          space.
        </p>

        <p>
          Observations come from the Copernicus Marine Service product{" "}
          <a
            className="text-ocean-dark underline decoration-border"
            href="https://doi.org/10.48670/moi-00129"
            target="_blank"
            rel="noreferrer"
          >
            SAR Sea Ice Berg Concentration and Individual Icebergs Observed with
            Sentinel-1 &amp; RCM
          </a>
          . The tracker uses its Sentinel-1 IW dataset, which detects icebergs in Copernicus{" "}
          <a
            className="text-ocean-dark underline decoration-border"
            href="https://sentiwiki.copernicus.eu/web/sentinel-1"
            target="_blank"
            rel="noreferrer"
          >
            Sentinel-1
          </a>{" "}
          SAR imagery and publishes a 7-day mosaic of detections every day.
          Synthetic aperture radar sees through cloud and polar night, so
          detection works year-round.
        </p>

        <h2 className="mt-10 font-medium text-2xl text-ink">How it works</h2>
        <ol className="list-decimal space-y-2 pl-6">
          <li>
            Every Sunday a scheduled job downloads the mosaics that end on each
            of the last four Saturdays, one per week.
          </li>
          <li>
            Detections within 2&nbsp;km of a known ship AIS track are dropped,
            because those are almost certainly vessels, not ice.
          </li>
          <li>
            Area (m²) and max length (m) are converted to nautical units and
            upserted into MongoDB.
          </li>
          <li>
            The Next.js front-end draws each detection from the latest weekly
            scan as a marker.
          </li>
        </ol>

        <h2 className="mt-10 font-medium text-2xl text-ink">Community photos</h2>
        <p>
          From the iceberg detail view you can upload sighting snapshots (JPEG, PNG,
          or WebP). Photos are anonymous and displayed immediately — they come from
          users, not SAR. The site reserves the right to remove abusive or infringing
          material if reported.
        </p>

        <h2 className="mt-10 font-medium text-2xl text-ink">About the IDs</h2>
        <p>
          Unlike the named Antarctic giants (A23A, A68, &hellip;), SAR-detected
          bergs off Newfoundland are anonymous: each weekly scan is a fresh
          snapshot. Every detection is its own record, named from its
          observation date and coordinates, e.g.{" "}
          <code>NA-20260416-50.2134N-53.4217W</code>, so re-running the importer
          never creates duplicates. The satellite cannot tell whether two
          detections a week apart are the same berg, so the tracker does not
          guess.
        </p>

        <h2 className="mt-10 font-medium text-2xl text-ink">Data quality</h2>
        <p>
          Every berg popup carries inline data-quality notes:
        </p>
        <ul className="list-disc space-y-2 pl-6">
          <li>
            <strong>Synthetic ID:</strong> SAR detections have no persistent
            satellite identifier. The name encodes the detection&rsquo;s date
            and position, so the same berg seen in two weekly scans appears
            under two names.
          </li>
          <li>
            <strong>Staleness warnings:</strong> amber for data older than
            30&nbsp;days, red for data older than one year.
          </li>
          <li>
            <strong>Thickness:</strong> not measured by SAR. The 3-D viewer
            uses a heuristic (≈ 32 % of the shorter footprint dimension, capped
            at 420&nbsp;m).
          </li>
        </ul>

        <h2 className="mt-10 font-medium text-2xl text-ink">Why it matters</h2>
        <p>
          Bergs in the alley are a navigation hazard for the transatlantic
          shipping lanes and the offshore oil platforms on the Grand Banks.
          They&rsquo;re also a quiet, beautiful signal of a changing cryosphere
          — the more meltwater Greenland&rsquo;s glaciers shed, the more
          calving events feed the current.
        </p>

        <h2 className="mt-10 font-medium text-2xl text-ink">Stack</h2>
        <ul className="list-disc space-y-1 pl-6">
          <li>Next.js 15 · Tailwind · React-Leaflet on the front-end</li>
          <li>FastAPI · MongoDB Atlas · pandas on the back-end</li>
          <li>Turborepo + pnpm workspaces</li>
          <li>
            <a
              className="text-ocean-dark underline decoration-border"
              href="https://github.com/rashodkorala/ice-berg-tracker"
              target="_blank"
              rel="noreferrer"
            >
              Source on GitHub
            </a>
          </li>
        </ul>

        <h2 className="mt-10 font-medium text-2xl text-ink">Colophon</h2>
        <p>
          Built by{" "}
          <a
            className="text-ocean-dark underline decoration-border"
            href="https://www.rashodkorala.com"
            target="_blank"
            rel="noreferrer"
          >
            Rashod
          </a>{" "}
          in Newfoundland. Get in touch:
        </p>
        <ul className="list-disc space-y-1 pl-6">
          <li>
            Web ·{" "}
            <a
              className="text-ocean-dark underline decoration-border"
              href="https://www.rashodkorala.com"
              target="_blank"
              rel="noreferrer"
            >
              rashodkorala.com
            </a>
          </li>
          <li>
            Email ·{" "}
            <a
              className="text-ocean-dark underline decoration-border"
              href="mailto:hello@rashodkorala.com"
            >
              hello@rashodkorala.com
            </a>
          </li>
          <li>
            GitHub ·{" "}
            <a
              className="text-ocean-dark underline decoration-border"
              href="https://github.com/rashodkorala"
              target="_blank"
              rel="noreferrer"
            >
              @rashodkorala
            </a>
          </li>
        </ul>

        <p className="mt-10 text-xs text-ink-light">
          Generated using E.U. Copernicus Marine Service Information;{" "}
          <a
            className="underline decoration-border"
            href="https://doi.org/10.48670/moi-00129"
            target="_blank"
            rel="noreferrer"
          >
            https://doi.org/10.48670/moi-00129
          </a>
          . Site code MIT.
        </p>
      </div>
    </div>
  );
}
