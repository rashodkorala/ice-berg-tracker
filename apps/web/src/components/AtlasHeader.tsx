import Link from "next/link";
import type { ReactNode } from "react";

import { Arrow } from "./Arrow";

/** The map page header: the title, what the scan holds, the page's actions and the key. */
export function AtlasHeader({ summary, actions, legend }: { summary: ReactNode; actions?: ReactNode; legend?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3 border-b-[1.5px] border-char px-[18px] pb-4 pt-2 min-[761px]:px-10">
      <div className="min-w-0">
        <h1 className="display text-[40px] leading-[0.9] text-char min-[761px]:text-[48px]">Map</h1>
        <p className="mt-2 max-w-2xl text-[15px] leading-snug text-char">{summary}</p>
      </div>
      {(actions || legend) && (
        <div className="flex flex-col gap-3 min-[761px]:flex-row min-[761px]:items-center min-[761px]:gap-6">
          {actions && <div className="flex flex-wrap gap-2.5">{actions}</div>}
          {legend && <div className="min-[761px]:order-first">{legend}</div>}
        </div>
      )}
    </div>
  );
}

/** The map's area under the header: the full height that is left on wide screens, most of the screen on phones. */
export function MapArea({ id, children }: { id?: string; children?: ReactNode }) {
  return (
    <section
      id={id}
      className="relative isolate h-[72dvh] min-h-[420px] w-full bg-paper-2 min-[640px]:h-auto min-[640px]:flex-1"
      aria-label="Map"
      data-map-area
    >
      {children}
    </section>
  );
}

/** A header pill: both actions share one size so they line up. */
export const HEADER_PILL = "border-[1.5px] px-[18px] py-2 text-[14px]";

export function ReportLink() {
  return (
    <Link href="/dashboard" className={`pill-line ${HEADER_PILL}`}>
      This week&rsquo;s report <Arrow />
    </Link>
  );
}
