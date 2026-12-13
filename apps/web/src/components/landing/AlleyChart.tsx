"use client";

import { createContext, Suspense, use, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { ALLEY, FOCUS_BOX, SUBJECT_BOX, TOWNS, projectToChart, type Position, type Town } from "@/lib/alley";

import styles from "./landing.module.css";
import { placeTownLabels, spotsAround, type LabelSpot } from "./townLabels";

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

// Each town's usual label spot, in CSS pixels from its marker: the leader runs dx right, then dy down.
// A label moves from here only when one of this week's bergs would sit under it (see townLabels.ts).
const TOWN_LABELS: Record<Town, { dx: number; dy: number; sub?: string }> = {
  HOPEDALE: { dx: 40, dy: 0 },
  "BATTLE HARBOUR": { dx: 46, dy: -6 },
  "ST. ANTHONY": { dx: 46, dy: 8 },
  TWILLINGATE: { dx: 52, dy: -4 },
  BONAVISTA: { dx: 50, dy: 4 },
  TORBAY: { dx: 44, dy: 0, sub: "NEAR ST. JOHN'S" },
};
const PLACE_NAMES = ["LABRADOR", "NEWFOUNDLAND", "LABRADOR SEA"];
// The name of the surveyed water. Unlike the scenery names it shows at every width: small charts
// have no room for it beside the island, so they set it on two lines at a point further north.
const ALLEY_NAME = ALLEY.places["ICEBERG ALLEY"];
const ALLEY_NAME_SMALL = ALLEY.places["ICEBERG ALLEY (NARROW)"];
// Below this width the chart drops the scenery place names and Torbay's second line.
const SMALL_CHART_PX = 760;
const CURRENT_PATH = "M" + ALLEY.current.map(([x, y]) => `${x},${y}`).join("L");
// The current's label sits beside its third point, off the Labrador coast.
const [CURRENT_LABEL_X, CURRENT_LABEL_Y] = ALLEY.current[2];

// Past this scale (CSS pixels per km, what a 1440 px wide screen gets) the chart stops growing,
// so wider screens show more coast around the focus instead of a bigger picture of the same coast.
const MAX_PX_PER_KM = 0.9;
// Room the subject needs around it, in CSS pixels: town labels run to the right,
// and Torbay's second line and the current's arrow sit below.
const SUBJECT_PAD = { left: 24, right: 210, top: 32, bottom: 48 };
// With text laid over the chart, the subject sits this far right of centre in the free column: the
// right column is empty below its tagline, so the chart leans that way and leaves the left column air.
const SUBJECT_SHIFT_RIGHT_PX = 64;

/** The chart's scale (CSS px per km) and the chart point at the svg's top-left corner. */
interface View {
  k: number;
  x0: number;
  y0: number;
}

/** A rectangle in CSS pixels, relative to the chart's top-left corner. */
interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

// Never zoom out so far that the edge of the drawn frame shows.
function frameFloor(width: number, height: number): number {
  return Math.max(width / ALLEY.w, height / ALLEY.h);
}

function clampToFrame(width: number, height: number, k: number, x0: number, y0: number): View {
  return {
    k,
    x0: Math.min(Math.max(x0, 0), ALLEY.w - width / k),
    y0: Math.min(Math.max(y0, 0), ALLEY.h - height / k),
  };
}

/** Fill the chart with the focus, as preserveAspectRatio "slice" would, up to the scale cap. */
function coverView(width: number, height: number): View {
  const cover = Math.min(Math.max(width / ALLEY.focus.w, height / ALLEY.focus.h), MAX_PX_PER_KM);
  const k = Math.max(cover, frameFloor(width, height));
  return clampToFrame(width, height, k, (ALLEY.w - width / k) / 2, (ALLEY.h - height / k) / 2);
}

/** Fit the subject into the free space between the text columns, so no text covers it. */
function fitView(width: number, height: number, free: Rect, shiftRightPx = 0): View {
  const [left, top, right, bottom] = SUBJECT_BOX;
  const availW = free.w - SUBJECT_PAD.left - SUBJECT_PAD.right;
  const availH = free.h - SUBJECT_PAD.top - SUBJECT_PAD.bottom;
  if (availW <= 0 || availH <= 0) return coverView(width, height);
  const fit = Math.min(availW / (right - left), availH / (bottom - top), MAX_PX_PER_KM);
  const k = Math.max(fit, frameFloor(width, height));
  // Where the subject's top-left corner lands, in pixels: centred in the free space, then shifted right.
  const px = free.x + SUBJECT_PAD.left + (availW - (right - left) * k) / 2 + shiftRightPx;
  const py = free.y + SUBJECT_PAD.top + (availH - (bottom - top) * k) / 2;
  return clampToFrame(width, height, k, left - px / k, top - py / k);
}

/** The free space the page leaves for the chart, if the page lays text over it. */
function freeSpace(svg: SVGSVGElement): Rect | null {
  const cell = svg.closest("[data-chart-poster]")?.querySelector("[data-chart-free]");
  if (!cell) return null;
  const r = cell.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  const s = svg.getBoundingClientRect();
  return { x: r.left - s.left, y: r.top - s.top, w: r.width, h: r.height };
}

// A berg dot, in CSS pixels: a solid ink disc with a paper outline, so a dot on the coastline or
// beside another dot still reads as its own mark. The chart key draws its sample from these too.
const BERG_R_PX = 6;
const BERG_OUTLINE_PX = 2;

interface ChartFrame {
  view: View;
  w: number;
  h: number;
  free: Rect | null;
  small: boolean;
}

/** The town markers, their leaders and labels, placed clear of the given bergs (chart points). */
function Towns({ bergs, frame }: { bergs: [number, number][]; frame: ChartFrame }) {
  const { view, small } = frame;
  const u = 1 / view.k;
  const toPx = (x: number, y: number) => ({ x: (x - view.x0) * view.k, y: (y - view.y0) * view.k });
  const marks = TOWNS.map((town) => {
    const [x, y] = ALLEY.places[town];
    const label = TOWN_LABELS[town];
    return {
      ...toPx(x, y),
      name: town,
      sub: small ? null : (label.sub ?? null),
      spots: spotsAround(small ? { dx: 12, dy: 0 } : label, !small && label.sub !== undefined),
    };
  });
  const keepClear = BERG_R_PX + BERG_OUTLINE_PX / 2 + 1;
  const { free } = frame;
  const spots = placeTownLabels(
    marks,
    bergs.map(([x, y]) => ({ ...toPx(x, y), r: keepClear })),
    frame,
    free && { left: free.x, top: free.y, right: free.x + free.w, bottom: free.y + free.h },
  );
  return (
    <g>
      {TOWNS.map((town, i) => {
        const [x, y] = ALLEY.places[town];
        const { dx, dy, side }: LabelSpot = spots[i];
        const sign = side === "right" ? 1 : -1;
        const anchor = side === "right" ? "start" : "end";
        const textX = x + (dx + sign * 5) * u;
        const sub = marks[i].sub;
        return (
          <g key={town}>
            <rect x={x - 3.5 * u} y={y - 3.5 * u} width={7 * u} height={7 * u} className={styles.town} />
            <path d={`M${x + sign * 5 * u},${y}H${x + dx * u}V${y + dy * u}`} className={styles.lead} />
            <Label x={textX} y={y + (dy + 4) * u} className={`${styles.lbl} ${styles.lblDark}`} anchor={anchor}>
              {town}
            </Label>
            {sub && (
              <Label x={textX} y={y + (dy + 19) * u} className={`${styles.lbl} ${styles.lblMinor}`} anchor={anchor}>
                {sub}
              </Label>
            )}
          </g>
        );
      })}
    </g>
  );
}

/** This week's bergs, drawn last so nothing covers them, and the town labels moved clear of them. */
function TownsAndBergs({ positions, frame }: { positions: Promise<Position[] | null>; frame: ChartFrame }) {
  const all = use(positions);
  const bergs = (all ?? []).flatMap((p) => {
    const at = projectToChart(p.lat, p.lon);
    return at ? [at] : [];
  });
  const u = 1 / frame.view.k;
  return (
    <>
      <Towns bergs={bergs} frame={frame} />
      <g>
        {bergs.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r={BERG_R_PX * u} className={styles.berg} />
        ))}
      </g>
    </>
  );
}

function Label({ x, y, children, className = styles.lbl, anchor = "middle" }: {
  x: number;
  y: number;
  children: string;
  className?: string;
  anchor?: "start" | "middle" | "end";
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
  const [layout, setLayout] = useState<{ w: number; h: number; free: Rect | null; view: View } | null>(null);
  const { setK } = useChartScale();

  useLayoutEffect(() => {
    const el = svg.current;
    if (!el) return;
    const measure = () => {
      const { width, height } = el.getBoundingClientRect();
      if (!width || !height) return;
      const free = freeSpace(el);
      // With text laid over the chart, fit the subject between the columns. With the chart in a
      // block of its own, fit the subject to the whole block, so no town is cut off at its edges.
      // Phones drop the labels, so there the coast fills the block instead.
      const view = free
        ? fitView(width, height, free, SUBJECT_SHIFT_RIGHT_PX)
        : width >= SMALL_CHART_PX
          ? fitView(width, height, { x: 0, y: 0, w: width, h: height })
          : coverView(width, height);
      setLayout({ w: width, h: height, free, view });
      setK(view.k);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [setK]);

  const size = layout && { w: layout.w, h: layout.h };
  const view = layout?.view;
  const u = view ? 1 / view.k : 1;
  // Until the chart is measured (and on the server), show the focus as a "slice" would.
  const viewBox =
    layout && view ? `${view.x0} ${view.y0} ${layout.w / view.k} ${layout.h / view.k}` : FOCUS_BOX.join(" ");
  const small = size ? size.w < SMALL_CHART_PX : false;
  const frame: ChartFrame | null = layout && { view: layout.view, w: layout.w, h: layout.h, free: layout.free, small };
  // Place names are scenery: when text sits over the chart, drop any that would land under it.
  const placeIsClear = (x: number, name: string) => {
    if (!layout?.free || !view) return true;
    const half = (name.length * 13 * 1.1) / 2; // 13px mono with 0.5em letter spacing
    const px = (x - view.x0) * view.k;
    return px - half >= layout.free.x && px + half <= layout.free.x + layout.free.w;
  };

  return (
    <svg
      ref={svg}
      className={styles.chart}
      viewBox={viewBox}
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

      {frame && (
        <>
          {!small &&
            PLACE_NAMES.map((name) => {
              const [x, y] = ALLEY.places[name];
              if (!placeIsClear(x, name)) return null;
              return (
                <Label key={name} x={x} y={y} className={styles.place}>
                  {name}
                </Label>
              );
            })}
          {small ? (
            <text x={ALLEY_NAME_SMALL[0]} y={ALLEY_NAME_SMALL[1]} className={`${styles.place} ${styles.placeSubject}`} textAnchor="middle">
              ICEBERG
              <tspan x={ALLEY_NAME_SMALL[0]} dy="1.3em">
                ALLEY
              </tspan>
            </text>
          ) : (
            <Label x={ALLEY_NAME[0]} y={ALLEY_NAME[1]} className={`${styles.place} ${styles.placeSubject}`}>
              ICEBERG ALLEY
            </Label>
          )}
          <path d={CURRENT_PATH} className={styles.current} markerEnd="url(#current-arrow)" />
          <Label x={CURRENT_LABEL_X + 14 * u} y={CURRENT_LABEL_Y} className={`${styles.lbl} ${styles.lblCurrent}`} anchor="start">
            LABRADOR CURRENT
          </Label>
          {/* Until the bergs arrive, the towns sit at their usual spots. */}
          <Suspense fallback={<Towns bergs={[]} frame={frame} />}>
            <TownsAndBergs positions={positions} frame={frame} />
          </Suspense>
        </>
      )}
    </svg>
  );
}

// A segment of the scale bar, in chart km.
const SCALE_STEP_KM = 50;

/** What the chart's two data marks are, drawn with the marks' own styles. */
export function ChartKey({ className }: { className: string }) {
  return (
    <div className={`mono-label ${styles.key} ${className}`}>
      <span>
        <svg width={2 * (BERG_R_PX + BERG_OUTLINE_PX)} height={2 * (BERG_R_PX + BERG_OUTLINE_PX)} style={{ "--u": 1 } as React.CSSProperties} aria-hidden="true">
          <circle cx={BERG_R_PX + BERG_OUTLINE_PX} cy={BERG_R_PX + BERG_OUTLINE_PX} r={BERG_R_PX} className={styles.berg} />
        </svg>
        Iceberg this week
      </span>
      <span>
        <svg width={22} height={6} aria-hidden="true">
          <path d="M0,3H22" className={styles.current} />
        </svg>
        Labrador Current
      </span>
    </div>
  );
}

/** The key, then 0 · 100 · 200 km at the chart's on-screen scale. */
export function ScaleBar() {
  const { k } = useChartScale();
  if (!k) return null;
  return (
    <div className={styles.scalebar}>
      <ChartKey className={styles.keyWide} />
      <div className={styles.bar} aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} style={{ width: SCALE_STEP_KM * k }} />
        ))}
      </div>
      <div className="mono-label" aria-hidden="true">0 · 100 · 200 km</div>
    </div>
  );
}
