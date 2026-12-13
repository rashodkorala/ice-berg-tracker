"use client";

import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { LatitudeBandBucket, SizeClassRow } from "@/lib/analytics";
import { formatCount } from "@/lib/format";

const BAR = "#1B6B93";
const INK = "#0E1726";
const INK_LIGHT = "#4A5465";
const GRID = "#E2E0DC";
const HOVER = "#E4EEF4";

function ChartCard({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <figure className="card p-5 sm:p-6">
      <figcaption>
        <h3 className="text-lg font-semibold tracking-tight text-ink">{title}</h3>
        <p className="mt-1 text-sm text-ink-light">{description}</p>
      </figcaption>
      {children}
    </figure>
  );
}

type Row = { label: string; count: number };

/** One horizontal bar per category, so long labels stay readable on a phone. */
function HorizontalBars({ rows, unit }: { rows: Row[]; unit: string }) {
  return (
    <div className="mt-5 w-full" style={{ height: rows.length * 40 + 24 }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 48, top: 0, bottom: 0 }}>
          <CartesianGrid stroke={GRID} horizontal={false} />
          <XAxis type="number" allowDecimals={false} stroke={GRID} tick={{ fill: INK_LIGHT, fontSize: 12 }} />
          <YAxis
            type="category"
            dataKey="label"
            width={84}
            stroke={GRID}
            tickLine={false}
            tick={{ fill: INK, fontSize: 13 }}
          />
          <Tooltip
            cursor={{ fill: HOVER }}
            formatter={(v: number) => [`${formatCount(v)} ${unit}`, null]}
            separator=""
            contentStyle={{ borderRadius: 8, border: `1px solid ${GRID}`, fontSize: 13 }}
          />
          <Bar dataKey="count" fill={BAR} radius={[0, 4, 4, 0]} maxBarSize={24} isAnimationActive={false}>
            <LabelList
              dataKey="count"
              position="right"
              fill={INK}
              fontSize={12}
              formatter={(v: number) => formatCount(v)}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function DashboardCharts({
  sizeClasses,
  shortestM,
  latitudeBands,
}: {
  sizeClasses: SizeClassRow[];
  shortestM: number | null;
  latitudeBands: LatitudeBandBucket[];
}) {
  // North at the top, as on a map.
  const northFirst = [...latitudeBands].reverse();

  return (
    <div className="mt-6 grid items-start gap-4 lg:grid-cols-2">
      <ChartCard
        title="Size class"
        description={
          shortestM != null
            ? `International Ice Patrol classes, by radar length. The shortest detection is ${Math.round(shortestM)} m long.`
            : "International Ice Patrol classes, by radar length."
        }
      >
        <HorizontalBars rows={sizeClasses} unit="icebergs" />
      </ChartCard>

      <ChartCard title="How far north" description="Icebergs in each 5 degree band of latitude.">
        {northFirst.length > 0 ? (
          <HorizontalBars rows={northFirst} unit="icebergs" />
        ) : (
          <p className="mt-5 text-sm text-ink-light">No positions in this scan.</p>
        )}
      </ChartCard>
    </div>
  );
}
