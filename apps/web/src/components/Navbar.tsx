"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV_LINKS = [
  { href: "/map", label: "Map" },
  { href: "/dashboard", label: "Dashboard" },
  { href: "/classify", label: "Classifier" },
  { href: "/about", label: "About" },
];

/** A berg in five blocks: the site's mark, drawn on the same grid as the voxel scenes. */
function BergMark() {
  return (
    <svg viewBox="0 0 20 20" className="h-5 w-5" aria-hidden="true">
      <rect x="8" y="2" width="4" height="4" className="fill-navy" />
      <rect x="4" y="6" width="12" height="4" className="fill-navy" />
      <rect x="0" y="10" width="20" height="2" className="fill-ocean" />
      <rect x="2" y="12" width="16" height="3" className="fill-ocean/50" />
      <rect x="6" y="15" width="8" height="3" className="fill-ocean/25" />
    </svg>
  );
}

export function Navbar() {
  const pathname = usePathname();

  return (
    <header className="z-30 border-b border-border bg-paper/95 backdrop-blur-sm sm:sticky sm:top-0">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:rounded-full focus:bg-navy focus:px-4 focus:py-2 focus:text-sm focus:text-white"
      >
        Skip to content
      </a>
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-2 sm:h-14 sm:px-6 sm:py-0">
        <Link href="/" className="flex min-h-11 items-center gap-2 text-base font-semibold tracking-tight text-ink">
          <BergMark />
          Iceberg Tracker
        </Link>
        <nav aria-label="Main" className="-mx-2 flex items-center text-sm">
          {NAV_LINKS.map((link) => {
            const current = pathname === link.href;
            return (
              <Link
                key={link.href}
                href={link.href}
                aria-current={current ? "page" : undefined}
                className={`flex min-h-11 items-center rounded-full px-2.5 transition-colors sm:px-3 ${
                  current ? "font-medium text-ink" : "text-ink-light hover:text-ink"
                }`}
              >
                <span className={current ? "border-b-2 border-ink pb-0.5" : "border-b-2 border-transparent pb-0.5"}>
                  {link.label}
                </span>
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
