"use client";

import { CircleMarker, Popup } from "react-leaflet";

import { Arrow } from "@/components/Arrow";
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
// Field journal ink (tailwind.config.ts); Leaflet takes colours as values, not classes.
const INK = "#1F3A9E";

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

function PopupFact({ label, children, wide = false }: { label: string; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? "col-span-2" : undefined}>
      <dt className="mono-label text-[10px] text-muted">{label}</dt>
      <dd className="mt-0.5 tabular-nums">{children}</dd>
    </div>
  );
}

function BergPopup({ iceberg, obs, onInspect }: BergPopupProps) {
  const stale = dataStaleWarning(obs.observed_at);
  const size = bergSize(obs);

  return (
    <Popup maxWidth={288} minWidth={0} autoPanPadding={[16, 16]}>
      <div className="p-4">
        <h3 className="display pr-6 text-[28px] leading-[0.9] text-char">{size.sizeClass?.name ?? "Iceberg"}</h3>
        {size.sizeClass && (
          <p className="mt-1.5 text-xs text-muted">
            {formatHeightRange(size.sizeClass)} above water, estimated from length
          </p>
        )}

        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 border-t border-rule pt-3">
          <PopupFact label="Length">
            <span className="font-semibold">{size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}</span>
          </PopupFact>
          <PopupFact label="Footprint">
            <span className="font-semibold">{formatArea(obs.area_sqnm)}</span>
          </PopupFact>
          <PopupFact label="Seen" wide>
            {formatDateTime(obs.observed_at)}
          </PopupFact>
          <PopupFact label="Satellite" wide>
            {formatFeed(obs.feed)}
          </PopupFact>
          <PopupFact label="Position" wide>
            {formatLatLon(obs.latitude, obs.longitude)}
          </PopupFact>
        </dl>

        {stale && <p className="mono-label mt-3 rounded-[4px] border-[1.5px] border-char px-2.5 py-1.5 text-[10px]">{stale.text}</p>}

        <button type="button" className="pill-dark mt-4 w-full justify-center" onClick={() => onInspect(iceberg)}>
          Size in 3D and photos <Arrow />
        </button>
        <p className="mono-label mt-2 break-words text-[10px] leading-snug text-muted">{iceberg.name}</p>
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
        color: INK,
        weight: 1,
        fillColor: INK,
        fillOpacity: 0.4,
      }}
      eventHandlers={withPopup ? undefined : { click: () => onInspect(iceberg) }}
    >
      {withPopup && <BergPopup iceberg={iceberg} obs={obs} onInspect={onInspect} />}
    </CircleMarker>
  );
}
