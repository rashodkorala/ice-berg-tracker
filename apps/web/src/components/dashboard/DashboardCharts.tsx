"use client";

import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type {
  DriftSpeedBucket,
  LatitudeBandBucket,
  SizeBucketRow,
  SourceDatum,
} from "@/lib/analytics";

const OCEAN = "#1B6B93";
const OCEAN_DARK = "#134B66";
const OCEAN_MID = "#3a7ea0";
const INK_LIGHT = "#6B6B6B";
const BAR_BG = "#E8F1F5";
const SOURCE_COLORS = [OCEAN, OCEAN_DARK];

function ChartCard({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  footer?: string;
}) {
  return (
    <div className="card overflow-hidden border border-border p-5 shadow-card">
      <div className="border-b border-border pb-3">
        <div className="eyebrow">Visualization</div>
        <h3 className="mt-1 font-serif text-xl text-ink">{title}</h3>
        {description && <p className="mt-2 text-xs text-ink-light">{description}</p>}
      </div>
      <div className="-mx-1 mt-4 h-[280px] w-full">{children}</div>
      {footer && <p className="mt-3 text-[11px] text-ink-light">{footer}</p>}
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
  driftSpeedBuckets,
  latitudeBands,
  sourceSplit,
  totalWithArea,
  trackSegments,
}: {
  sizeBuckets: SizeBucketRow[];
  driftSpeedBuckets: DriftSpeedBucket[];
  latitudeBands: LatitudeBandBucket[];
  sourceSplit: SourceDatum[];
  totalWithArea: number;
  trackSegments: number;
}) {
  const sizeRows = sizeDatum(sizeBuckets);

  const hasDrift = driftSpeedBuckets.some((b) => b.count > 0);
  const hasLat = latitudeBands.length > 0 && latitudeBands.some((b) => b.count > 0);
  const sourceTotal = sourceSplit.reduce((a, b) => a + (b.value > 0 ? b.value : 0), 0);
  const hasSource = sourceTotal > 0;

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
        title="Inferred drift speed"
        description="Nautical miles per day along straight chords between successive fixes."
        footer={
          !hasDrift
            ? trackSegments === 0
              ? "No multi-point tracks — widen METNO_WEEKS and reseed to link successive weeks."
              : undefined
            : undefined
        }
      >
        {!hasDrift ? (
          <p className="flex h-full items-center justify-center px-4 text-center text-sm text-ink-light">
            {trackSegments === 0
              ? "At least two points per iceberg are needed to derive segment speeds."
              : "Tracks present but speeds did not accumulate into buckets (check timelines)."}
          </p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={driftSpeedBuckets} margin={{ left: 4, right: 16, bottom: 8, top: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E0DCD7" vertical={false} />
              <XAxis dataKey="label" stroke={INK_LIGHT} tick={{ fill: "#2C2C2C", fontSize: 11 }} />
              <YAxis stroke={INK_LIGHT} tick={{ fill: "#2C2C2C", fontSize: 12 }} allowDecimals={false} />
              <Tooltip
                formatter={(v: number | string) =>
                  `${v} trajectory segment${typeof v === "number" && v === 1 ? "" : "s"}`
                }
                cursor={{ fill: BAR_BG }}
                contentStyle={{ borderRadius: 8, border: "1px solid #E0DCD7" }}
              />
              <Bar dataKey="count" fill={OCEAN_DARK} radius={[4, 4, 0, 0]} maxBarSize={48}>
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

      <ChartCard
        title="Source mix"
        description="met.no SAR footprints vs NOAA USNIC / PolarWatch catalog naming."
      >
        {!hasSource ? (
          <p className="flex h-full items-center justify-center px-4 text-center text-sm text-ink-light">
            No iceberg records returned from this seed.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={sourceSplit}
                dataKey="value"
                nameKey="name"
                cx="50%"
                cy="50%"
                outerRadius={90}
                innerRadius={42}
                paddingAngle={2}
              >
                {sourceSplit.map((_, i) => (
                  <Cell key={i} fill={SOURCE_COLORS[i % SOURCE_COLORS.length]} stroke="#F5F2EE" />
                ))}
              </Pie>
              <Tooltip
                formatter={(v: number | string, name: string) => [`${Number(v).toLocaleString()}`, name]}
                contentStyle={{ borderRadius: 8, border: "1px solid #E0DCD7" }}
              />
              <Legend
                wrapperStyle={{ fontSize: "12px" }}
                formatter={(value) => <span style={{ color: "#2C2C2C" }}>{value}</span>}
              />
            </PieChart>
          </ResponsiveContainer>
        )}
      </ChartCard>
    </div>
  );
}
