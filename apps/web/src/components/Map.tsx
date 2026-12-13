"use client";

import { Suspense, use, useEffect, useState, type ReactNode } from "react";

import { AtlasHeader, HEADER_PILL, MapArea, ReportLink } from "./AtlasHeader";
import type { Framing } from "./MapView";
import { StatusMessage } from "./StatusMessage";
import { formatCount } from "@/lib/format";
import type { Iceberg } from "@/lib/types";

type MapViewComponent = typeof import("./MapView").default;

// The map's client code (Leaflet and the markers) runs in the browser only, so it is loaded after the page.
// Not next/dynamic: its lazy component suspends on every first render, even with the code already here,
// and React then holds the map back for 300ms after showing the fallback, which the front page's turn waits out.
let loadedMapView: MapViewComponent | null = null;
let mapViewLoading: Promise<MapViewComponent> | null = null;

/** Loads the map's client code once; a failed load is forgotten so the next call tries again. */
export function loadMapView(): Promise<MapViewComponent> {
  mapViewLoading ??= import("./MapView").then(
    (module) => (loadedMapView = module.default),
    (error: unknown) => {
      mapViewLoading = null;
      throw error;
    },
  );
  return mapViewLoading;
}

/** The map's client code: at once when it is already loaded, otherwise null until it arrives. */
function useMapView(): MapViewComponent | null {
  const [mapView, setMapView] = useState(() => loadedMapView);
  const [loadError, setLoadError] = useState<unknown>(null);
  // Thrown during render so the route's error page shows it, as for any other failure.
  if (loadError) throw loadError;

  useEffect(() => {
    if (mapView) return;
    let current = true;
    loadMapView().then(
      (loaded) => current && setMapView(() => loaded),
      (error: unknown) => current && setLoadError(error ?? new Error("The map's code could not be loaded")),
    );
    return () => {
      current = false;
    };
  }, [mapView]);

  return mapView;
}

/** What the map page shows for one scan. */
export type MapScan =
  | {
      status: "ok";
      icebergs: Iceberg[];
      /** Every detection in the scan, for the button that frames them all. */
      total: number;
      summary: string;
    }
  | { status: "empty" }
  | { status: "error"; message: string };

function showAllLabel(total: number): string {
  return total === 1 ? "Show the 1 iceberg" : `Show all ${formatCount(total)} icebergs`;
}

interface MapProps {
  scan: Promise<MapScan>;
  legend: ReactNode;
}

/**
 * The map page's header and map, which share the framing: the coast first, the whole survey on request.
 * The header's wrapper and the map area stay outside the scan's Suspense boundaries, so each is one element
 * from the first frame on.
 */
export function Map({ scan, legend }: MapProps) {
  const [framing, setFraming] = useState<Framing>("coast");

  return (
    <>
      {/* One element whatever the header shows, for the front page's transition (globals.css). */}
      <div data-map-header>
        <Suspense fallback={<AtlasHeader summary={<span role="status">Loading the latest scan.</span>} />}>
          <MapHeader scan={scan} legend={legend} framing={framing} onFramingChange={setFraming} />
        </Suspense>
      </div>
      <MapArea id="map-area">
        <Suspense>
          <MapBody scan={scan} framing={framing} />
        </Suspense>
      </MapArea>
    </>
  );
}

function MapHeader({
  scan,
  legend,
  framing,
  onFramingChange,
}: {
  scan: Promise<MapScan>;
  legend: ReactNode;
  framing: Framing;
  onFramingChange: (framing: Framing) => void;
}) {
  const result = use(scan);
  if (result.status !== "ok") {
    return <AtlasHeader summary="Icebergs detected by Sentinel-1 radar in the latest weekly scan." actions={<ReportLink />} />;
  }

  const onCoast = framing === "coast";
  return (
    <AtlasHeader
      summary={result.summary}
      legend={legend}
      actions={
        <>
          <button
            type="button"
            aria-controls="map-area"
            onClick={() => onFramingChange(onCoast ? "survey" : "coast")}
            className={`pill-dark border-char hover:border-ink ${HEADER_PILL}`}
          >
            {onCoast ? showAllLabel(result.total) : "Back to the coast"}
          </button>
          <ReportLink />
          <p role="status" className="sr-only">
            {onCoast ? "The map shows the coast of Newfoundland and Labrador." : "The map shows the whole survey."}
          </p>
        </>
      }
    />
  );
}

function MapBody({ scan, framing }: { scan: Promise<MapScan>; framing: Framing }) {
  const result = use(scan);
  if (result.status === "ok") return <LoadedMap icebergs={result.icebergs} framing={framing} />;
  if (result.status === "error") {
    return (
      <StatusMessage title="The map data could not be loaded" action={{ href: "/map", label: "Try again" }} detail={result.message}>
        The data server did not answer. It sleeps when idle and can take a minute to wake up.
      </StatusMessage>
    );
  }
  return (
    <StatusMessage title="No icebergs in the latest scan">
      The weekly scan has no detections to show yet. New scans arrive every Sunday.
    </StatusMessage>
  );
}

function LoadedMap({ icebergs, framing }: { icebergs: Iceberg[]; framing: Framing }) {
  const MapView = useMapView();
  if (!MapView) {
    return (
      <div className="flex h-full w-full items-center justify-center bg-paper-2">
        <p role="status" className="mono-label text-muted">
          Loading the map
        </p>
      </div>
    );
  }
  return <MapView icebergs={icebergs} framing={framing} />;
}
