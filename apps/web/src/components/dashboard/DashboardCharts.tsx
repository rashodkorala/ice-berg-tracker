"use client";

import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { LatitudeBandBucket, SizeClassRow } from "@/lib/analytics";
import { formatCount } from "@/lib/format";

// Field journal colours (tailwind.config.ts): Recharts takes them as values, not classes.
const INK = "#1F3A9E";
const CHAR = "#1C1F24";
const MUTED = "#62666D";
const RULE = "#CBC2B0";
const PAPER_2 = "#E8E1D2";
const SHEET = "#F6F3EC";
const MONO = "var(--font-mono), ui-monospace, monospace";

function ChartCard({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <figure className="border-t border-rule pt-4">
      <figcaption>
        <h3 className="mono-label text-char">{title}</h3>
        <p className="mt-2 text-[15px] text-muted">{description}</p>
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
          <CartesianGrid stroke={RULE} strokeDasharray="2 4" horizontal={false} />
          <XAxis
            type="number"
            allowDecimals={false}
            stroke={RULE}
            tick={{ fill: MUTED, fontSize: 11, fontFamily: MONO }}
          />
          <YAxis
            type="category"
            dataKey="label"
            width={84}
            stroke={CHAR}
            tickLine={false}
            tick={{ fill: CHAR, fontSize: 13 }}
          />
          <Tooltip
            cursor={{ fill: PAPER_2 }}
            formatter={(v: number) => [`${formatCount(v)} ${unit}`, null]}
            separator=""
            contentStyle={{ borderRadius: 4, border: `1.5px solid ${CHAR}`, background: SHEET, fontSize: 13 }}
          />
          <Bar dataKey="count" fill={INK} maxBarSize={18} isAnimationActive={false}>
            <LabelList
              dataKey="count"
              position="right"
              fill={INK}
              fontSize={12}
              fontFamily={MONO}
              fontWeight={600}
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
    <div className="mt-6 grid items-start gap-x-10 gap-y-8 lg:grid-cols-2">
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
          <p className="mt-5 text-[15px] text-muted">No positions in this scan.</p>
        )}
      </ChartCard>
    </div>
  );
}
