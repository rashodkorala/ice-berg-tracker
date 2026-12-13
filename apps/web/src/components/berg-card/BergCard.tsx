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

/** Stepping through a list of bergs from inside the card: the berg's place in it and the moves. */
export interface BergCardNav {
  /** 1-based position of the shown berg in the list. */
  position: number;
  total: number;
  onPrevious: () => void;
  onNext: () => void;
}

interface BergCardProps {
  iceberg: Iceberg | null;
  onClose: () => void;
  nav?: BergCardNav;
}

/** The berg's specimen sheet: a dialog on desktop, a bottom sheet on phones. */
export default function BergCard({ iceberg, onClose, nav }: BergCardProps) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const sheet = useRef<HTMLElement>(null);
  const isOpen = iceberg != null;

  // Opening and closing, not each berg shown: stepping to the next berg keeps focus where it is.
  useEffect(() => {
    if (!isOpen) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeButton.current?.focus();
    return () => {
      document.body.style.overflow = overflow;
      opener?.focus();
    };
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (nav && e.key === "ArrowLeft" && nav.position > 1) nav.onPrevious();
      else if (nav && e.key === "ArrowRight" && nav.position < nav.total) nav.onNext();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, onClose, nav]);

  // A new berg starts at the top of the sheet, not wherever the last one was scrolled to.
  useEffect(() => {
    sheet.current?.scrollTo({ top: 0 });
  }, [iceberg?.name]);

  if (!iceberg?.latest_observation) return null;

  const obs = iceberg.latest_observation;
  const size = bergSize(obs);
  const stale = dataStaleWarning(obs.observed_at);

  // A portal, so the map's stacking context cannot put anything above the dialog.
  return createPortal(
    <div className={styles.backdrop} onClick={onClose}>
      <article
        ref={sheet}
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

        {nav && (
          <nav className={`${styles.stepper} mono-label`} aria-label="Step through the list">
            <button type="button" onClick={nav.onPrevious} disabled={nav.position <= 1} aria-label="Previous iceberg">
              <svg viewBox="0 0 14 10" width="13" height="10" aria-hidden="true">
                <path d="M13 5H2M6 1.5 2.5 5 6 8.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <span className={styles.stepWord}>Previous</span>
            </button>
            <span className={styles.stepCount} aria-live="polite">
              {nav.position} of {nav.total}
            </span>
            <button type="button" onClick={nav.onNext} disabled={nav.position >= nav.total} aria-label="Next iceberg">
              <span className={styles.stepWord}>Next</span>
              <svg viewBox="0 0 14 10" width="13" height="10" aria-hidden="true">
                <path d="M1 5h11M8 1.5 11.5 5 8 8.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </nav>
        )}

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
                <td colSpan={2}>{formatDateTime(obs.observed_at)}</td>
              </tr>
              <tr>
                <th scope="row">Satellite</th>
                <td colSpan={2}>{formatFeed(obs.feed)}</td>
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
