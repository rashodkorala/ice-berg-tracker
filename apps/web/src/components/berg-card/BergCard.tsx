"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import { BergCardIcons, type IconRow } from "@/components/berg-card/BergCardIcons";
import { BergPhotos } from "@/components/berg-card/BergPhotos";
import {
  dataStaleWarning,
  formatArea,
  formatDate,
  formatDateTime,
  formatFeed,
  formatLatLon,
  formatTime,
  satelliteOf,
} from "@/lib/format";
import { distanceKm } from "@/lib/geo";
import { SHIP_LENGTH_M, bergSize, formatHeightRange, formatLength, pitchComparison, type BergSize } from "@/lib/iceberg-size";
import { ST_JOHNS, formatDistance, nearestPlace } from "@/lib/places";
import type { Iceberg, LatestObservation } from "@/lib/types";

import styles from "./berg-card.module.css";

const BergPlate = dynamic(() => import("@/components/berg-card/BergPlate").then((m) => m.BergPlate), {
  ssr: false,
  loading: () => <div className={styles.plateFallback}>Loading the 3D view</div>,
});

// A football pitch at FIFA's recommended size, 105 by 68 m; the footprint uses pitchComparison.
const PITCH_LENGTH_M = 105;
const SMALL_NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

function lengthInPitches(lengthM: number): string {
  const n = Math.floor(lengthM / PITCH_LENGTH_M);
  if (n === 0) return "shorter than a football pitch";
  if (n === 1) return "longer than a football pitch";
  return `longer than ${n < SMALL_NUMBERS.length ? SMALL_NUMBERS[n] : n} football pitches end to end`;
}

/** The card's plain-words paragraph, from the detection's own fields. */
function describe(obs: LatestObservation, size: BergSize): string {
  const place = nearestPlace({ lat: obs.latitude, lon: obs.longitude });
  const where = place ? `, about ${formatDistance(place.km)} from ${place.name}` : "";
  const seen = `Seen by ${satelliteOf(obs.feed)} radar on ${formatDate(obs.observed_at)} at ${formatTime(obs.observed_at)} UTC${where}.`;
  if (size.lengthM == null) return `${seen} The radar did not report its length.`;
  const footprint = size.areaM2 != null ? `, and its footprint covers ${pitchComparison(size.areaM2)}` : "";
  return `${seen} At ${formatLength(size.lengthM)} it is ${lengthInPitches(size.lengthM)}${footprint}.`;
}

function iconRows(obs: LatestObservation, size: BergSize): IconRow[] {
  const fromStJohns = distanceKm({ lat: obs.latitude, lon: obs.longitude }, ST_JOHNS);
  return [
    {
      icon: "radar",
      title: "Seen by radar",
      body: `${satelliteOf(obs.feed)} images the sea through cloud and the polar night.`,
    },
    {
      icon: "sizeClass",
      title: size.sizeClass ? `${size.sizeClass.shortName} class` : "Size class unknown",
      body: size.sizeClass
        ? "Size classes from the International Ice Patrol."
        : "The radar did not report a length to class it by.",
    },
    {
      icon: "distance",
      title: `${formatDistance(fromStJohns)} from St. John’s`,
      body: "As the crow flies, from where it was seen.",
    },
  ];
}

interface BergCardProps {
  iceberg: Iceberg | null;
  onClose: () => void;
}

/** The berg's specimen sheet: a dialog on desktop, a bottom sheet on phones. */
export default function BergCard({ iceberg, onClose }: BergCardProps) {
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!iceberg) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    closeButton.current?.focus();
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      opener?.focus();
    };
  }, [iceberg, onClose]);

  if (!iceberg?.latest_observation) return null;

  const obs = iceberg.latest_observation;
  const size = bergSize(obs);
  const stale = dataStaleWarning(obs.observed_at);

  // A portal, so the map's stacking context cannot put anything above the dialog.
  return createPortal(
    <div className={styles.backdrop} onClick={onClose}>
      <article
        className={styles.sheet}
        role="dialog"
        aria-modal="true"
        aria-labelledby="berg-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button ref={closeButton} type="button" onClick={onClose} className={`${styles.close} mono-label`}>
          Close
          <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
            <path d="M5 5l10 10M15 5L5 15" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
        </button>

        <div>
          <h2 id="berg-title" className={`display ${styles.title}`}>
            {size.sizeClass?.name ?? "Iceberg"}
          </h2>
          <div className={`${styles.id} mono-label`}>{iceberg.name}</div>
          {stale && <p className={`${styles.stale} mono-label`}>{stale.text}</p>}
          <p className={styles.desc}>{describe(obs, size)}</p>
          <table className={styles.facts}>
            <tbody>
              <tr>
                <th scope="row">Length</th>
                <td>{size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}</td>
                <td>radar</td>
              </tr>
              <tr>
                <th scope="row">Footprint</th>
                <td>{formatArea(obs.area_sqnm)}</td>
                <td>radar</td>
              </tr>
              <tr>
                <th scope="row">Height above water</th>
                <td>{size.sizeClass ? formatHeightRange(size.sizeClass) : "Unknown"}</td>
                <td>estimated</td>
              </tr>
              <tr>
                <th scope="row">Seen</th>
                <td>{formatDateTime(obs.observed_at)}</td>
                <td />
              </tr>
              <tr>
                <th scope="row">Satellite</th>
                <td>{formatFeed(obs.feed)}</td>
                <td />
              </tr>
            </tbody>
          </table>
        </div>

        <div className={styles.right}>
          <div className={`${styles.seen} mono-label`}>
            Seen here
            <br />
            {formatLatLon(obs.latitude, obs.longitude)}
          </div>
          <div className={`${styles.badge} tag`}>Illustrative</div>
          {size.footprint && size.sizeClass ? (
            <BergPlate footprint={size.footprint} sizeClass={size.sizeClass} seedKey={iceberg.name} />
          ) : (
            <p className={styles.plateFallback}>
              No 3D view: the radar did not report both a length and an area for this detection.
            </p>
          )}
          <BergCardIcons rows={iconRows(obs, size)} />
        </div>

        <p className={`${styles.note} mono-label`}>
          Illustrative, drawn to scale beside a {SHIP_LENGTH_M} m container ship. The real shape is unknown:
          length and area are the radar&rsquo;s, height is the middle of the size class. Drag to turn it. Each
          week&rsquo;s detections stand alone: the satellite cannot tell whether a berg seen next week is the
          same one.
        </p>

        <div className={styles.photos}>
          <BergPhotos icebergName={iceberg.name} />
        </div>
      </article>
    </div>,
    document.body,
  );
}
