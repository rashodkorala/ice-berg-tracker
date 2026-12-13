import Link from "next/link";
import { Fragment } from "react";

import { HeroBackdrop } from "@/components/landing/HeroBackdrop";
import { loadIcebergs } from "@/lib/api";
import { describeScan, summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

const PRODUCT_ID = "SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007";

// How a detection reaches the map, in order.
const STEPS = [
  {
    title: "Detect",
    tint: "bg-tint-ice",
    body: "Sentinel-1 radar satellites image the Arctic seas through cloud and the polar night. Copernicus Marine picks out the bright specks that look like ice and publishes each one as a point with a position, a length and an area.",
  },
  {
    title: "Clean",
    tint: "bg-tint-floe",
    body: "Specks within 2 km of a ship’s reported position are dropped, because they are most likely the ship. So are points on land: Copernicus reports some islands and rocks as icebergs.",
  },
  {
    title: "Map",
    tint: "bg-tint-lilac",
    body: "Every Sunday the site loads the scan for the week ending Saturday. Each iceberg is a dot with no identity: the satellite cannot tell which berg is which from one week to the next.",
  },
  {
    title: "Next",
    tint: "bg-tint-dawn",
    body: "Detections from Sentinel-1’s extra-wide mode and the RADARSAT Constellation are collected too. They join the map once one berg seen by several satellites can be merged into a single dot.",
  },
];

export default async function HomePage() {
  const result = await loadIcebergs();

  return (
    <>
      <HeroBackdrop />

      <section className="mx-auto grid w-full max-w-[1600px] gap-x-12 gap-y-6 px-4 pb-12 pt-8 sm:px-6 sm:pt-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:pb-16">
        <div>
          <h1 className="text-[clamp(2.75rem,1.6rem+4.6vw,5.25rem)] font-semibold leading-[0.95] tracking-[-0.035em] text-ink">
            Iceberg Tracker
          </h1>
          <span className="mt-4 inline-flex rounded-full bg-signal px-3 py-1 text-sm font-medium text-ink">
            Updated weekly
          </span>
        </div>

        <div className="max-w-2xl">
          <p className="text-xl leading-snug text-ink sm:text-2xl sm:leading-snug">
            Satellites find icebergs with radar, through cloud and the polar night. This site maps
            the ones found in the Arctic and the northwest Atlantic in the latest weekly scan.
          </p>

          {result.status === "ok" ? (
            <p className="mt-5 text-base text-ink-light">
              {describeScan(summarizeScan(result.data))}, from Copernicus Marine.
            </p>
          ) : (
            <p role="status" className="mt-5 text-base text-ink-light">
              This week&rsquo;s figures are unavailable: the data server did not answer. It can
              take a minute to wake up.{" "}
              <Link href="/" className="link">
                Try again
              </Link>
            </p>
          )}

          <div className="mt-6 flex flex-wrap gap-3">
            <Link href="/map" className="button-primary">
              Open the map
            </Link>
            <Link href="/dashboard" className="button-secondary">
              See this week&rsquo;s numbers
            </Link>
          </div>
        </div>
      </section>

      <section aria-labelledby="how-title" className="mx-auto w-full max-w-[1600px] px-4 pb-12 sm:px-6 lg:pb-16">
        <h2 id="how-title" className="sr-only">
          How it works
        </h2>
        <ol className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {STEPS.map((step, i) => (
            <li key={step.title} className={`rounded-2xl p-6 ${step.tint}`}>
              <div className="flex items-baseline gap-3">
                <span className="text-4xl font-medium tabular-nums tracking-tight text-navy" aria-hidden="true">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <h3 className="text-xl font-semibold tracking-tight text-ink">{step.title}</h3>
              </div>
              <p className="mt-4 text-base leading-relaxed text-ink">{step.body}</p>
            </li>
          ))}
        </ol>
        <p className="mt-6 max-w-3xl text-sm text-ink-light">
          The detections are the Copernicus Marine product{" "}
          <a className="link" href="https://doi.org/10.48670/moi-00129" target="_blank" rel="noreferrer">
            {PRODUCT_ID.split("_").map((part, i) => (
              <Fragment key={i}>
                {i > 0 && (
                  <>
                    _<wbr />
                  </>
                )}
                {part}
              </Fragment>
            ))}
          </a>
          , and the coastline that filters out islands is OpenStreetMap&rsquo;s land polygons, under
          the Open Database License.{" "}
          <Link href="/about" className="link">
            More about the data
          </Link>
        </p>
      </section>
    </>
  );
}
