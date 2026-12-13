import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { ProductId } from "@/components/ProductId";

export const metadata: Metadata = {
  title: "About | Iceberg Tracker",
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-12">
      <h2 className="text-2xl font-semibold tracking-tight text-ink">{title}</h2>
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  );
}

function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a className="link" href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  );
}

export default function AboutPage() {
  return (
    <article className="mx-auto w-full max-w-2xl px-4 py-12 text-base leading-relaxed text-ink sm:px-6 sm:py-16">
      <h1 className="text-4xl font-semibold tracking-tight">About the tracker</h1>
      <p className="mt-6 text-lg leading-relaxed">
        Every spring, icebergs calved off Greenland&rsquo;s glaciers drift south on the Labrador
        Current into iceberg alley, the stretch of ocean between Labrador, Newfoundland and the
        Grand Banks. Iceberg Tracker puts them on a map, week by week, from space.
      </p>

      <Section title="Where the data comes from">
        <p>
          The detections come from synthetic aperture radar on the Sentinel-1 satellites and the
          RADARSAT Constellation, published by the Copernicus Marine Service as{" "}
          <ProductId />
          . Radar sees through cloud and the polar night, so detection works all year.
        </p>
        <p>
          Each detection is a point with a position, an area, a length and a radar brightness.
          There are no images and no identities.
        </p>
      </Section>

      <Section title="How a detection reaches the map">
        <ol className="list-decimal space-y-3 pl-6 marker:text-ink-light">
          <li>
            Every Sunday at 06:00 UTC a scheduled job downloads each feed&rsquo;s mosaic ending
            on Saturday, so weekly scans never overlap.
          </li>
          <li>
            Detections within 2 km of a ship&rsquo;s AIS position are dropped, since they are
            most likely the ship.
          </li>
          <li>
            Detections on land are dropped too: Copernicus reports some islands and rocks as
            icebergs. A detection goes if its point lies on or inside an OpenStreetMap land
            polygon.
          </li>
          <li>
            Each detection is named from its date and position, such as{" "}
            <code className="break-words font-mono text-sm">NA-20261203-59.7349N-43.9336W</code>, so
            loading the same scan twice updates records instead of duplicating them.
          </li>
          <li>
            The map shows the newest scan from Sentinel-1&rsquo;s IW mode. Detections from its
            extra-wide (EW) mode and from RADARSAT are stored too. The feeds overlap, so one berg
            can appear in two or three of them, a little apart; they join the map once those
            detections can be merged.
          </li>
        </ol>
      </Section>

      <Section title="What a dot is, and is not">
        <p>
          A dot is one detection in one week. The satellite cannot tell whether a berg seen next
          week is the same one, so the tracker does not guess.
        </p>
        <p>
          An early version linked detections week to week by nearest neighbour and drew drift
          paths. To test them, one week&rsquo;s positions were shuffled within 1 degree cells,
          keeping the density but destroying identity. The linker matched 47% of real detections
          and 49% of shuffled ones: the paths were chance pairings, so they were removed.
        </p>
      </Section>

      <Section title="Size and height">
        <p>
          Length and footprint area come from the radar. Height does not: the berg card estimates
          it from length with the International Ice Patrol&rsquo;s North Atlantic size classes,
          and says so. The 3D view draws an ellipse with the measured length and area at the
          middle height of the class, beside a 300 m container ship for scale. It is an
          illustration, not the berg&rsquo;s real shape.
        </p>
      </Section>

      <Section title="Visitor photos">
        <p>
          From a berg&rsquo;s detail view you can add a photo of it (JPEG, PNG or WebP). Photos
          are anonymous unless you add a name, appear straight away, and come from people, not the
          satellite. Abusive or infringing photos may be removed when reported.
        </p>
      </Section>

      <Section title="Why it matters">
        <p>
          Bergs in the alley are a hazard for the transatlantic shipping lanes and the offshore
          platforms on the Grand Banks. They are also a signal of a changing Arctic: the more ice
          Greenland&rsquo;s glaciers shed, the more bergs the current carries south.
        </p>
      </Section>

      <Section title="Who made it">
        <p>
          Built by{" "}
          <External href="https://www.rashodkorala.com">Rashod</External> in Newfoundland, with
          Next.js, FastAPI and MongoDB. The{" "}
          <External href="https://github.com/rashodkorala/ice-berg-tracker">source is on GitHub</External>{" "}
          under the MIT license. Questions or corrections:{" "}
          <a className="link" href="mailto:hello@rashodkorala.com">
            hello@rashodkorala.com
          </a>
          .
        </p>
        <p>
          The site also has a write-up of a{" "}
          <Link className="link" href="/classify">
            small neural network that tells icebergs from ships
          </Link>{" "}
          in radar images.
        </p>
      </Section>

      <Section title="Credits">
        <p className="text-sm text-ink-light">
          Generated using E.U. Copernicus Marine Service Information;{" "}
          <External href="https://doi.org/10.48670/moi-00129">doi.org/10.48670/moi-00129</External>.
          Land polygons &copy; OpenStreetMap contributors, available under the{" "}
          <External href="https://opendatacommons.org/licenses/odbl/">Open Database License</External>, from{" "}
          <External href="https://osmdata.openstreetmap.de/data/land-polygons.html">osmdata.openstreetmap.de</External>.
          Basemap tiles &copy; Esri, with data from Esri, HERE, Garmin and &copy; OpenStreetMap
          contributors. Size classes from the{" "}
          <External href="https://www.navcen.uscg.gov/sites/default/files/pdf/iip/Iceberg_Formation.pdf">
            International Ice Patrol
          </External>
          . Typefaces Google Sans and Google Sans Code, under the SIL Open Font License.
        </p>
      </Section>
    </article>
  );
}
