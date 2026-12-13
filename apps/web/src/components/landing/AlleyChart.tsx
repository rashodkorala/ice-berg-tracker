"use client";

import { createContext, Suspense, use, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { ALLEY, TOWNS, projectToChart, type Position, type Town } from "@/lib/alley";

import styles from "./landing.module.css";

/** CSS pixels per chart km, shared by the chart and the scale bar; null until measured. */
const ScaleContext = createContext<{ k: number | null; setK: (k: number) => void } | null>(null);

export function ChartScaleProvider({ children }: { children: ReactNode }) {
  const [k, setK] = useState<number | null>(null);
  return <ScaleContext value={{ k, setK }}>{children}</ScaleContext>;
}

function useChartScale() {
  const scale = useContext(ScaleContext);
  if (!scale) throw new Error("The alley chart and scale bar need a ChartScaleProvider");
  return scale;
}

// Where each town's label goes, in CSS pixels from its marker: the leader runs dx right, then dy down.
const TOWN_LABELS: Record<Town, { dx: number; dy: number; sub?: string }> = {
  HOPEDALE: { dx: 40, dy: 0 },
  "BATTLE HARBOUR": { dx: 46, dy: -6 },
  "ST. ANTHONY": { dx: 46, dy: 8 },
  TWILLINGATE: { dx: 52, dy: -4 },
  BONAVISTA: { dx: 50, dy: 4 },
  TORBAY: { dx: 44, dy: 0, sub: "NEAR ST. JOHN'S" },
};
const PLACE_NAMES = ["LABRADOR", "NEWFOUNDLAND", "LABRADOR SEA"];
// Below this width the chart drops place names, ring ticks and coordinates.
const SMALL_CHART_PX = 700;
const CURRENT_PATH = "M" + ALLEY.current.map(([x, y]) => `${x},${y}`).join("L");
// The current's label sits beside its third point, off the Labrador coast.
const [CURRENT_LABEL_X, CURRENT_LABEL_Y] = ALLEY.current[2];

function BergDots({ positions, u }: { positions: Promise<Position[] | null>; u: number }) {
  const all = use(positions);
  if (!all) return null;
  return (
    <g>
      {all.map((p, i) => {
        const at = projectToChart(p.lat, p.lon);
        return at && <circle key={i} cx={at[0]} cy={at[1]} r={4 * u} className={styles.berg} />;
      })}
    </g>
  );
}

function Label({ x, y, children, className = styles.lbl, anchor = "middle" }: {
  x: number;
  y: number;
  children: string;
  className?: string;
  anchor?: "start" | "middle";
}) {
  return (
    <text x={x} y={y} className={className} textAnchor={anchor}>
      {children}
    </text>
  );
}

/**
 * The full-bleed chart of Iceberg Alley. Labels are sized in CSS pixels, so the chart redraws
 * them whenever its on-screen scale changes; the coastline strokes do not scale at all.
 */
export function AlleyChart({ positions }: { positions: Promise<Position[] | null> }) {
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const { setK } = useChartScale();

  useLayoutEffect(() => {
    const el = svg.current;
    if (!el) return;
    const measure = () => {
      const { width, height } = el.getBoundingClientRect();
      if (!width || !height) return;
      setSize({ w: width, h: height });
      // preserveAspectRatio "slice" scales by the larger ratio.
      setK(Math.max(width / ALLEY.w, height / ALLEY.h));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [setK]);

  const k = size ? Math.max(size.w / ALLEY.w, size.h / ALLEY.h) : null;
  const u = k ? 1 / k : 1;
  const small = size ? size.w < SMALL_CHART_PX : false;

  return (
    <svg
      ref={svg}
      className={styles.chart}
      viewBox={`0 0 ${ALLEY.w} ${ALLEY.h}`}
      preserveAspectRatio="xMidYMid slice"
      style={{ "--u": u } as React.CSSProperties}
      role="img"
      aria-label="Chart of Iceberg Alley along the coast of Labrador and Newfoundland, with this week's detections"
    >
      <defs>
        <marker id="current-arrow" viewBox="0 0 10 10" refX={8} refY={5} markerWidth={7} markerHeight={7} orient="auto-start-reverse">
          <path d="M0,0L10,5L0,10z" fill="#E0532C" />
        </marker>
      </defs>
      {/* Outermost first, alternating dotted and solid. */}
      {ALLEY.rings
        .slice()
        .reverse()
        .map((ring, i) => (
          <path key={ring.km} d={ring.d} className={`${styles.ring} ${i % 2 ? "" : styles.ringDotted}`} />
        ))}
      <path d={ALLEY.land} className={styles.land} />
      <Suspense fallback={null}>
        <BergDots positions={positions} u={u} />
      </Suspense>

      {size && (
        <>
          {!small &&
            ALLEY.rings.map((ring, i) => {
              const [x, y] = ring.tick;
              const top = y - (60 + i * 26) * u;
              return (
                <g key={ring.km}>
                  <path d={`M${x},${y - 5 * u}V${top + 6 * u}`} className={styles.lead} />
                  <rect x={x - 5 * u} y={y - 5 * u} width={10 * u} height={10 * u} className={styles.tick} />
                  <Label x={x} y={top}>{`+${ring.km} km`}</Label>
                </g>
              );
            })}
          {!small &&
            PLACE_NAMES.map((name) => {
              const [x, y] = ALLEY.places[name];
              return (
                <Label key={name} x={x} y={y} className={styles.place}>
                  {name}
                </Label>
              );
            })}
          <path d={CURRENT_PATH} className={styles.current} markerEnd="url(#current-arrow)" />
          <Label x={CURRENT_LABEL_X + 14 * u} y={CURRENT_LABEL_Y} anchor="start">
            LABRADOR CURRENT
          </Label>
          {TOWNS.map((town) => {
            const [x, y, lat, lon] = ALLEY.places[town];
            const label = TOWN_LABELS[town];
            const dx = small ? 12 : label.dx;
            const dy = small ? 0 : label.dy;
            return (
              <g key={town}>
                <rect x={x - 3.5 * u} y={y - 3.5 * u} width={7 * u} height={7 * u} className={styles.town} />
                <path d={`M${x + 5 * u},${y}H${x + dx * u}V${y + dy * u}`} className={styles.lead} />
                <Label x={x + (dx + 5) * u} y={y + (dy + 4) * u} className={`${styles.lbl} ${styles.lblDark}`} anchor="start">
                  {town}
                </Label>
                {!small && (
                  <Label x={x + (dx + 5) * u} y={y + (dy + 20) * u} anchor="start">
                    {label.sub ?? `${lat.toFixed(2)}° N ${Math.abs(lon).toFixed(2)}° W`}
                  </Label>
                )}
              </g>
            );
          })}
        </>
      )}
    </svg>
  );
}

// A segment of the scale bar, in chart km.
const SCALE_STEP_KM = 50;

/** 0 · 100 · 200 km, at the chart's on-screen scale. */
export function ScaleBar() {
  const { k } = useChartScale();
  if (!k) return null;
  return (
    <div className={styles.scalebar} aria-hidden="true">
      <div className={styles.bar}>
        {[0, 1, 2, 3].map((i) => (
          <span key={i} style={{ width: SCALE_STEP_KM * k }} />
        ))}
      </div>
      <div className="mono-label">0 · 100 · 200 km</div>
    </div>
  );
}
