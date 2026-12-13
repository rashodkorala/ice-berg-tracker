"use client";

import dynamic from "next/dynamic";
import type { LatLngBoundsExpression, LatLngExpression } from "leaflet";
import { useEffect, useMemo, useState } from "react";
import { MapContainer, TileLayer, useMap } from "react-leaflet";

import { IcebergMarker } from "./IcebergMarker";
import { useMediaQuery } from "@/lib/use-media-query";
import type { Iceberg } from "@/lib/types";

const IcebergSizeModal = dynamic(() => import("./IcebergSizeModal"), {
  ssr: false,
});

interface MapViewProps {
  icebergs: Iceberg[];
}

// The view before the bergs' bounds are fitted: the NW Atlantic, Iceberg Alley's waters.
const FALLBACK_CENTER: LatLngExpression = [55, -52];
const FALLBACK_ZOOM = 4;
// Esri's keyless light gray canvas: a base layer plus a separate place-name layer drawn on top.
const ESRI_CANVAS = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas";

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

function FitToBounds({ bounds }: { bounds: LatLngBoundsExpression | null }) {
  const map = useMap();
  useEffect(() => {
    if (!bounds) return;
    map.fitBounds(bounds, { padding: [40, 40], maxZoom: 6, animate: false });
  }, [bounds, map]);
  return null;
}

export default function MapView({ icebergs }: MapViewProps) {
  const bounds = useMemo(() => computeBounds(icebergs), [icebergs]);
  const [inspectTarget, setInspectTarget] = useState<Iceberg | null>(null);
  // On a phone a popup has little room inside the map, so a tap opens the bottom sheet instead.
  const compact = useMediaQuery("(max-width: 639px)");

  return (
    <>
    <MapContainer
      center={FALLBACK_CENTER}
      zoom={FALLBACK_ZOOM}
      minZoom={2}
      maxZoom={10}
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
      />
      <TileLayer url={`${ESRI_CANVAS}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`} maxNativeZoom={16} />
      <FitToBounds bounds={bounds} />
      {icebergs.map((iceberg) => (
        <IcebergMarker key={iceberg.name} iceberg={iceberg} onInspect={setInspectTarget} withPopup={!compact} />
      ))}
    </MapContainer>
    <IcebergSizeModal iceberg={inspectTarget} onClose={() => setInspectTarget(null)} />
    </>
  );
}
