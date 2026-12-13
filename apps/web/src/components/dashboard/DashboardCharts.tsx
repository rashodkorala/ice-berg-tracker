"use client";

import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { LatitudeBandBucket, SizeBucketRow } from "@/lib/analytics";

const OCEAN = "#1B6B93";
const OCEAN_MID = "#3a7ea0";
const INK_LIGHT = "#6B6B6B";
const BAR_BG = "#E8F1F5";

function ChartCard({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <div className="card overflow-hidden border border-border p-5 shadow-card">
      <div className="border-b border-border pb-3">
        <div className="small-label">Visualization</div>
        <h3 className="mt-1 font-medium text-xl text-ink">{title}</h3>
        {description && <p className="mt-2 text-xs text-ink-light">{description}</p>}
      </div>
      <div className="-mx-1 mt-4 h-[280px] w-full">{children}</div>
    </div>
  );
}

const sizeDatum = (buckets: SizeBucketRow[]) =>
  buckets.map((b) => ({
    label: `${b.label} (${b.range})`,
    short: b.label,
    count: b.count,
  }));

export function DashboardCharts({
  sizeBuckets,
  latitudeBands,
  totalWithArea,
}: {
  sizeBuckets: SizeBucketRow[];
  latitudeBands: LatitudeBandBucket[];
  totalWithArea: number;
}) {
  const sizeRows = sizeDatum(sizeBuckets);

  const hasLat = latitudeBands.length > 0 && latitudeBands.some((b) => b.count > 0);

  return (
    <div className="mt-12 grid gap-8 lg:grid-cols-2">
      <ChartCard
        title="SAR footprint size"
        description={`${totalWithArea.toLocaleString()} detections share a usable footprint (${sizeRows.reduce((a, b) => a + b.count, 0)} bucketed)`}
      >
        {totalWithArea === 0 ? (
          <p className="flex h-full items-center justify-center px-4 text-center text-sm text-ink-light">
            No footprint areas loaded — seed the database so buckets can populate.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={sizeRows} margin={{ left: 4, right: 16, bottom: 8, top: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E0DCD7" vertical={false} />
              <XAxis dataKey="short" stroke={INK_LIGHT} tick={{ fill: "#2C2C2C", fontSize: 12 }} />
              <YAxis stroke={INK_LIGHT} tick={{ fill: "#2C2C2C", fontSize: 12 }} allowDecimals={false} />
              <Tooltip
                formatter={(v: number | string) =>
                  `${typeof v === "number" ? v : v} iceberg${typeof v === "number" && v === 1 ? "" : "s"}`
                }
                labelFormatter={(_, payload) => {
                  const p = payload?.[0]?.payload as { label?: string; short?: string };
                  return p?.label ?? "";
                }}
                cursor={{ fill: BAR_BG }}
                contentStyle={{ borderRadius: 8, border: "1px solid #E0DCD7" }}
              />
              <Bar dataKey="count" fill={OCEAN} radius={[4, 4, 0, 0]} maxBarSize={56}>
                <LabelList dataKey="count" position="top" fill={INK_LIGHT} fontSize={11} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartCard>

      <ChartCard
        title="Latitude of detections"
        description="5° latitude belts with at least one detection."
      >
        {!hasLat ? (
          <p className="flex h-full items-center justify-center px-4 text-center text-sm text-ink-light">
            No latitude values on loaded records.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={latitudeBands} margin={{ left: 4, right: 12, bottom: 48, top: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E0DCD7" vertical={false} />
              <XAxis
                dataKey="label"
                stroke={INK_LIGHT}
                interval={0}
                angle={latitudeBands.length > 6 ? -26 : 0}
                height={latitudeBands.length > 6 ? 56 : 32}
                textAnchor={latitudeBands.length > 6 ? "end" : "middle"}
                tick={{ fill: "#2C2C2C", fontSize: 10 }}
              />
              <YAxis stroke={INK_LIGHT} tick={{ fill: "#2C2C2C", fontSize: 12 }} allowDecimals={false} />
              <Tooltip
                formatter={(v: number | string) => `${v}`}
                cursor={{ fill: BAR_BG }}
                contentStyle={{ borderRadius: 8, border: "1px solid #E0DCD7" }}
              />
              <Bar dataKey="count" fill={OCEAN_MID} radius={[4, 4, 0, 0]} maxBarSize={48}>
                <LabelList dataKey="count" position="top" fill={INK_LIGHT} fontSize={11} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartCard>
    </div>
  );
}
