"use client";

import dynamic from "next/dynamic";
import { useState, type ReactNode } from "react";

import { AtlasHeader, HEADER_PILL, MapArea, ReportLink } from "./AtlasHeader";
import type { Framing } from "./MapView";
import { formatCount } from "@/lib/format";
import type { Iceberg } from "@/lib/types";

const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full w-full items-center justify-center bg-paper-2">
      <p role="status" className="mono-label text-muted">
        Loading the map
      </p>
    </div>
  ),
});

function showAllLabel(total: number): string {
  return total === 1 ? "Show the 1 iceberg" : `Show all ${formatCount(total)} icebergs`;
}

interface MapProps {
  icebergs: Iceberg[];
  /** Every detection in the scan, for the button that frames them all. */
  total: number;
  summary: ReactNode;
  legend: ReactNode;
}

/** The map page's header and map, which share the framing: the coast first, the whole survey on request. */
export function Map({ icebergs, total, summary, legend }: MapProps) {
  const [framing, setFraming] = useState<Framing>("coast");
  const onCoast = framing === "coast";

  return (
    <>
      <AtlasHeader
        summary={summary}
        legend={legend}
        actions={
          <>
            <button
              type="button"
              aria-controls="map-area"
              onClick={() => setFraming(onCoast ? "survey" : "coast")}
              className={`pill-dark border-char hover:border-ink ${HEADER_PILL}`}
            >
              {onCoast ? showAllLabel(total) : "Back to the coast"}
            </button>
            <ReportLink />
            <p role="status" className="sr-only">
              {onCoast ? "The map shows the coast of Newfoundland and Labrador." : "The map shows the whole survey."}
            </p>
          </>
        }
      />
      <MapArea id="map-area">
        <MapView icebergs={icebergs} framing={framing} />
      </MapArea>
    </>
  );
}
