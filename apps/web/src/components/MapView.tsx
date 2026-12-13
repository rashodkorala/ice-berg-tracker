"use client";

import dynamic from "next/dynamic";
import type { FitBoundsOptions, LatLngBoundsExpression, Map as LeafletMap } from "leaflet";
import { useEffect, useMemo, useRef, useState } from "react";
import { MapContainer, TileLayer, useMap } from "react-leaflet";

import { IcebergMarker } from "./IcebergMarker";
import { coastSubjectBounds } from "@/lib/alley";
import { announceMapDrawn } from "@/lib/map-drawn";
import { MAP_TILE_ORIGIN } from "@/lib/map-tiles";
import { useMediaQuery, useReducedMotion } from "@/lib/use-media-query";
import type { Iceberg } from "@/lib/types";

const BergCard = dynamic(() => import("./berg-card/BergCard"), {
  ssr: false,
});

/** What the map is framed on: the coast of Newfoundland and Labrador, or every detection in the survey. */
export type Framing = "coast" | "survey";

interface MapViewProps {
  icebergs: Iceberg[];
  framing: Framing;
}

// The zoom control's width plus its 10px margin: nothing framed should sit under it.
const ZOOM_CONTROL_PX = 44;
const MAX_FIT_ZOOM = 6;

/** Padding of 7.5% of the map's smaller side, 24 to 48px, and clear of the zoom control on the left. */
function fitOptions(map: LeafletMap): FitBoundsOptions {
  const { x, y } = map.getSize();
  const pad = Math.round(Math.min(48, Math.max(24, Math.min(x, y) * 0.075)));
  return { paddingTopLeft: [pad + ZOOM_CONTROL_PX, pad], paddingBottomRight: [pad, pad], maxZoom: MAX_FIT_ZOOM };
}

// Esri's keyless light gray canvas: a base layer plus a separate place-name layer drawn on top.
const ESRI_CANVAS = `${MAP_TILE_ORIGIN}/ArcGIS/rest/services/Canvas`;
// Leaflet fires "load" when every tile in view has arrived.
const BASE_TILE_EVENTS = { load: announceMapDrawn };

function computeBounds(icebergs: Iceberg[]): LatLngBoundsExpression | null {
  const coords: [number, number][] = [];
  for (const b of icebergs) {
    const o = b.latest_observation;
    if (o) coords.push([o.latitude, o.longitude]);
  }
  if (coords.length === 0) return null;

  let minLat = coords[0][0];
  let maxLat = coords[0][0];
  let minLon = coords[0][1];
  let maxLon = coords[0][1];
  for (const [lat, lon] of coords) {
    if (lat < minLat) minLat = lat;
    if (lat > maxLat) maxLat = lat;
    if (lon < minLon) minLon = lon;
    if (lon > maxLon) maxLon = lon;
  }
  return [
    [minLat, minLon],
    [maxLat, maxLon],
  ];
}

/** Frames the map: the first framing is set at once, later ones fly there. */
function FlyToFraming({ bounds }: { bounds: LatLngBoundsExpression }) {
  const map = useMap();
  const reducedMotion = useReducedMotion();
  const framed = useRef(false);
  useEffect(() => {
    // The pill's new label can rewrap the header and resize the map; Leaflet only notices window resizes.
    map.invalidateSize();
    const options = fitOptions(map);
    if (!framed.current || reducedMotion) map.fitBounds(bounds, { ...options, animate: false });
    else map.flyToBounds(bounds, { ...options, duration: 1.2 });
    framed.current = true;
  }, [bounds, map, reducedMotion]);
  return null;
}

export default function MapView({ icebergs, framing }: MapViewProps) {
  const surveyBounds = useMemo(() => computeBounds(icebergs), [icebergs]);
  const coastBounds = useMemo(() => coastSubjectBounds(icebergs), [icebergs]);
  // With no positioned detections there is nothing wider to show, so the coast stays the view.
  const bounds = framing === "survey" && surveyBounds ? surveyBounds : coastBounds;
  const [inspectTarget, setInspectTarget] = useState<Iceberg | null>(null);
  // On a phone a popup has little room inside the map, so a tap opens the bottom sheet instead.
  const compact = useMediaQuery("(max-width: 639px)");

  return (
    <>
    <MapContainer
      // A starting view only: FlyToFraming fits the coast with padding sized to the map.
      bounds={coastBounds}
      minZoom={2}
      maxZoom={10}
      // Fine steps let the coast fill the map; whole zoom levels often leave it half the size.
      zoomSnap={0.1}
      worldCopyJump
      // Web Mercator ends near 85 degrees; stop the view from drifting into the blank beyond.
      maxBounds={[
        [-85, -Infinity],
        [85, Infinity],
      ]}
      maxBoundsViscosity={1}
      scrollWheelZoom
      className="h-full w-full"
      attributionControl
    >
      <TileLayer
        url={`${ESRI_CANVAS}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`}
        attribution='Tiles &copy; <a href="https://www.esri.com/">Esri</a> - Esri, HERE, Garmin, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        maxNativeZoom={16}
        eventHandlers={BASE_TILE_EVENTS}
      />
      <TileLayer url={`${ESRI_CANVAS}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`} maxNativeZoom={16} />
      <FlyToFraming bounds={bounds} />
      {icebergs.map((iceberg) => (
        <IcebergMarker key={iceberg.name} iceberg={iceberg} onInspect={setInspectTarget} withPopup={!compact} />
      ))}
    </MapContainer>
    <BergCard iceberg={inspectTarget} onClose={() => setInspectTarget(null)} />
    </>
  );
}
