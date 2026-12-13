"use client";

import { CircleMarker, Popup } from "react-leaflet";

import { dataStaleWarning, formatArea, formatDateTime, formatFeed, formatLatLon } from "@/lib/format";
import { bergSize, formatHeightRange, formatLength } from "@/lib/iceberg-size";
import type { Iceberg, LatestObservation } from "@/lib/types";

interface IcebergMarkerProps {
  iceberg: Iceberg;
  /** Opens the berg's detail view (wired from `MapView`). */
  onInspect: (iceberg: Iceberg) => void;
  /** Show a summary popup on click; without one, a click opens the detail view directly. */
  withPopup: boolean;
}

const BASE_RADIUS = 4;

function radiusForArea(area: number | null | undefined): number {
  if (!area || area <= 0) return BASE_RADIUS;
  // Log scaling because SAR footprints span several orders of magnitude (~10^-4 sq nm and up).
  // 3 px per decade, centred so the median berg (~10^-3) is ~6 px.
  const r = 3 * Math.log10(area) + 15;
  return Math.max(3, Math.min(16, r));
}

interface BergPopupProps {
  iceberg: Iceberg;
  obs: LatestObservation;
  onInspect: (iceberg: Iceberg) => void;
}

function BergPopup({ iceberg, obs, onInspect }: BergPopupProps) {
  const stale = dataStaleWarning(obs.observed_at);
  const size = bergSize(obs);

  return (
    <Popup maxWidth={288} minWidth={0} autoPanPadding={[16, 16]}>
      <div className="p-4">
        <h3 className="pr-6 text-base font-semibold leading-snug text-ink">
          {size.sizeClass?.name ?? "Iceberg"}
        </h3>
        {size.sizeClass && (
          <p className="mt-0.5 text-xs text-ink-light">
            {formatHeightRange(size.sizeClass)} above water, estimated from length
          </p>
        )}

        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2">
          <div>
            <dt className="text-xs text-ink-light">Length</dt>
            <dd className="font-medium tabular-nums">
              {size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-light">Footprint</dt>
            <dd className="font-medium tabular-nums">{formatArea(obs.area_sqnm)}</dd>
          </div>
          <div className="col-span-2">
            <dt className="text-xs text-ink-light">Seen</dt>
            <dd className="tabular-nums">{formatDateTime(obs.observed_at)}</dd>
          </div>
          <div className="col-span-2">
            <dt className="text-xs text-ink-light">Satellite</dt>
            <dd>{formatFeed(obs.feed)}</dd>
          </div>
          <div className="col-span-2">
            <dt className="text-xs text-ink-light">Position</dt>
            <dd className="tabular-nums">{formatLatLon(obs.latitude, obs.longitude)}</dd>
          </div>
        </dl>

        {stale && (
          <p
            className={`mt-3 rounded-md px-2.5 py-1.5 text-xs ${
              stale.level === "danger" ? "bg-red-50 text-red-800" : "bg-amber-50 text-amber-900"
            }`}
          >
            {stale.text}
          </p>
        )}

        <button
          type="button"
          className="button-primary mt-4 w-full"
          onClick={() => onInspect(iceberg)}
        >
          Size in 3D and photos
        </button>
        <p className="mt-2 break-words font-mono text-xs leading-snug text-ink-light">{iceberg.name}</p>
      </div>
    </Popup>
  );
}

export function IcebergMarker({ iceberg, onInspect, withPopup }: IcebergMarkerProps) {
  const obs = iceberg.latest_observation;
  if (!obs) return null;

  return (
    <CircleMarker
      center={[obs.latitude, obs.longitude]}
      radius={radiusForArea(obs.area_sqnm)}
      pathOptions={{
        color: "#134B66",
        weight: 1,
        fillColor: "#1B6B93",
        fillOpacity: 0.45,
      }}
      eventHandlers={withPopup ? undefined : { click: () => onInspect(iceberg) }}
    >
      {withPopup && <BergPopup iceberg={iceberg} obs={obs} onInspect={onInspect} />}
    </CircleMarker>
  );
}
