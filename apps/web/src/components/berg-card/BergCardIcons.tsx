import type { ReactNode } from "react";

import styles from "./berg-card.module.css";

/*
 * The berg card's three line icons. They are stand-ins: the owner will hand-draw replacements,
 * which go here as SVGs drawn on the same 54 by 40 box, and nowhere else changes.
 */
const STROKE = { fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinejoin: "round" } as const;

function RadarIcon() {
  return (
    <svg viewBox="0 0 54 40" {...STROKE} aria-hidden="true">
      <rect x="20" y="13" width="14" height="10" rx="1" />
      <path d="M4 9h14v14H4zM36 13h14v14H36z" transform="translate(0 -2)" />
      <path d="M27 23v6M21 33c4 3 8 3 12 0" />
      <path d="M18 34c6 5 12 5 18 0" opacity=".6" />
    </svg>
  );
}

function SizeClassIcon() {
  return (
    <svg viewBox="0 0 54 40" {...STROKE} aria-hidden="true">
      <path d="M4 26h46v8H4z" />
      <path d="M10 26v4M16 26v3M22 26v4M28 26v3M34 26v4M40 26v3M46 26v4" />
      <path d="M14 22l8-14 5 6 4-5 9 13z" fill="currentColor" fillOpacity=".12" />
    </svg>
  );
}

function DistanceIcon() {
  return (
    <svg viewBox="0 0 54 40" {...STROKE} aria-hidden="true">
      <circle cx="12" cy="30" r="4" />
      <circle cx="44" cy="9" r="4" fill="currentColor" fillOpacity=".15" />
      <path d="M15 27C26 20 30 16 41 11" strokeDasharray="2 4" strokeLinecap="round" />
    </svg>
  );
}

const ICONS = { radar: RadarIcon, sizeClass: SizeClassIcon, distance: DistanceIcon };

export interface IconRow {
  icon: keyof typeof ICONS;
  title: ReactNode;
  body: ReactNode;
}

export function BergCardIcons({ rows }: { rows: IconRow[] }) {
  return (
    <ul className={styles.icons}>
      {rows.map((row) => {
        const Icon = ICONS[row.icon];
        return (
          <li key={row.icon}>
            <Icon />
            <b>{row.title}</b>
            <span>{row.body}</span>
          </li>
        );
      })}
    </ul>
  );
}
