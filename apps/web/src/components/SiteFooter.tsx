import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";
import { BRAND, SECTIONS, TAGLINE } from "@/components/site";

import styles from "./SiteFooter.module.css";

/**
 * The owner's photograph of Torbay at the foot of every page, printed with
 * apps/api/scripts/dither_print.py at 1100 px wide (the command is in docs/design/field-journal.md).
 */
const FOOTER_IMAGE = "/img/footer-torbay.png";

const DATA_LINKS = [
  { href: "https://doi.org/10.48670/moi-00129", label: "Copernicus Marine" },
  { href: "https://osmdata.openstreetmap.de/data/land-polygons.html", label: "OpenStreetMap land" },
  {
    href: "https://www.navcen.uscg.gov/sites/default/files/pdf/iip/Iceberg_Formation.pdf",
    label: "Ice Patrol sizes",
  },
];

const PROJECT_LINKS = [
  { href: "https://github.com/rashodkorala/ice-berg-tracker", label: "Source on GitHub" },
  { href: "/about", label: "How it works" },
  { href: "/classify", label: "Iceberg or ship" },
  { href: "/about#credits", label: "Credits" },
];

function FooterLink({ href, label }: { href: string; label: string }) {
  if (href.startsWith("/")) return <Link href={href}>{label}</Link>;
  return (
    <a href={href} target="_blank" rel="noreferrer">
      {label}
    </a>
  );
}

function Column({ title, links }: { title: string; links: readonly { href: string; label: string }[] }) {
  return (
    <div>
      <h2>{title}</h2>
      <ul>
        {links.map((link) => (
          <li key={link.href}>
            <FooterLink {...link} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SiteFooter() {
  return (
    <footer className={styles.foot}>
      <div className={styles.top}>
        <div>
          <Link className={styles.brand} href="/">
            <BrandMark />
            <span>{BRAND}</span>
          </Link>
          <p className={styles.about}>{TAGLINE}</p>
          <p className={styles.made}>
            Built by{" "}
            <a href="https://www.rashodkorala.com" target="_blank" rel="noreferrer">
              Rashod
            </a>{" "}
            in Newfoundland.
          </p>
        </div>
        <Column title="Explore" links={SECTIONS} />
        <Column title="Data" links={DATA_LINKS} />
        <Column title="Project" links={PROJECT_LINKS} />
        <p className={styles.credit}>
          Iceberg detections generated using E.U. Copernicus Marine Service Information. Land and
          coastline &copy; OpenStreetMap contributors, under the{" "}
          <a href="https://opendatacommons.org/licenses/odbl/" target="_blank" rel="noreferrer">
            Open Database License
          </a>
          . Map basemap &copy; Esri.
        </p>
      </div>
      <div className={styles.art}>
        {/* A dithered print shown at its own pixels: next/image would resample it. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={FOOTER_IMAGE}
          alt="Houses above the breakwater in Torbay, Newfoundland, printed in blue ink"
          width={1100}
          height={440}
        />
        <span className={`${styles.cap} mono-label`}>Torbay · 47.66° N 52.73° W</span>
      </div>
    </footer>
  );
}
