"use client";

import { useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { LearningCurve } from "@/lib/types";

// Validated with the dataviz palette checker against the white card surface.
const SERIES = [
  { key: "train", name: "Training chips", color: "#2370cd" },
  { key: "stop", name: "Held-back chips", color: "#e76624" },
] as const;
const INK = "#2C2C2C";
const INK_LIGHT = "#6B6B6B";
const GRID = "#E0DCD7";

type Row = { epoch: number; train: number; stop: number };

function LineKey({ color }: { color: string }) {
  return <span className="inline-block h-0.5 w-4 rounded" style={{ backgroundColor: color }} />;
}

function CurveTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: { dataKey: string; value: number }[];
  label?: number;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="card px-3 py-2 text-xs">
      <div className="text-ink-light">Epoch {label}</div>
      {SERIES.map((s) => {
        const value = payload.find((p) => p.dataKey === s.key)?.value;
        return (
          <div key={s.key} className="mt-1 flex items-center gap-2">
            <LineKey color={s.color} />
            <span className="font-semibold tabular-nums text-ink">{value?.toFixed(3)}</span>
            <span className="text-ink-light">{s.name}</span>
          </div>
        );
      })}
    </div>
  );
}

export function LearningCurves({
  curves,
  bestEpochs,
}: {
  curves: LearningCurve[];
  bestEpochs: number[];
}) {
  const [fold, setFold] = useState(0);
  const curve = curves[fold];
  const best = bestEpochs[fold];
  const rows: Row[] = curve.train_loss.map((train, i) => ({
    epoch: i + 1,
    train,
    stop: curve.stop_loss[i],
  }));
  const ticks = [1, ...Array.from({ length: Math.floor(rows.length / 10) }, (_, i) => (i + 1) * 10)];

  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-ink-light">
          {SERIES.map((s) => (
            <span key={s.key} className="flex items-center gap-2">
              <LineKey color={s.color} />
              {s.name}
            </span>
          ))}
        </div>
        <div className="flex items-center gap-1" role="group" aria-label="Fold">
          <span className="small-label mr-1" aria-hidden="true">
            Fold
          </span>
          {curves.map((_, i) => (
            <button
              key={i}
              type="button"
              aria-pressed={i === fold}
              aria-label={`Fold ${i + 1}`}
              onClick={() => setFold(i)}
              className={`h-7 w-7 rounded-sm text-xs tabular-nums transition-colors ${
                i === fold
                  ? "bg-ocean-dark text-white"
                  : "text-ink-light hover:bg-ocean-light hover:text-ocean-dark"
              }`}
            >
              {i + 1}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 h-[280px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ left: 0, right: 12, top: 16, bottom: 8 }}>
            <CartesianGrid stroke={GRID} vertical={false} />
            <XAxis
              dataKey="epoch"
              type="number"
              domain={[1, rows.length]}
              ticks={ticks}
              stroke={GRID}
              tick={{ fill: INK_LIGHT, fontSize: 12 }}
              label={{ value: "Epoch", position: "insideBottomRight", offset: -4, fill: INK_LIGHT, fontSize: 12 }}
            />
            <YAxis
              domain={[0, "auto"]}
              stroke={GRID}
              width={40}
              tick={{ fill: INK_LIGHT, fontSize: 12 }}
              tickFormatter={(v: number) => v.toFixed(1)}
            />
            <Tooltip content={<CurveTooltip />} cursor={{ stroke: INK_LIGHT, strokeWidth: 1 }} />
            <ReferenceLine
              x={best}
              stroke={INK_LIGHT}
              label={{
                value: `kept: epoch ${best}`,
                position: best > rows.length / 2 ? "insideTopRight" : "insideTopLeft",
                fill: INK,
                fontSize: 12,
              }}
            />
            {SERIES.map((s) => (
              <Line
                key={s.key}
                dataKey={s.key}
                name={s.name}
                stroke={s.color}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, stroke: "#ffffff", strokeWidth: 2 }}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-ink-light hover:text-ocean-dark">
          Fold {fold + 1} as a table
        </summary>
        <div className="mt-2 max-h-64 overflow-y-auto">
          <table className="w-full text-xs tabular-nums">
            <thead className="sticky top-0 bg-white">
              <tr className="border-b border-border text-left">
                <th className="small-label py-1 pr-4">Epoch</th>
                <th className="small-label py-1 pr-4">Training loss</th>
                <th className="small-label py-1">Held-back loss</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((r) => (
                <tr key={r.epoch} className={r.epoch === best ? "bg-ocean-light" : undefined}>
                  <td className="py-1 pr-4 text-ink">{r.epoch}</td>
                  <td className="py-1 pr-4 text-ink">{r.train.toFixed(3)}</td>
                  <td className="py-1 text-ink">{r.stop.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
