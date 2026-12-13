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

// Field journal colours (tailwind.config.ts). The two series differ in colour and in dash, so
// they stay apart without the orange the rulebook keeps for "you are here".
const SERIES = [
  { key: "train", name: "Training chips", color: "#1F3A9E", dash: undefined },
  { key: "stop", name: "Held-back chips", color: "#1C1F24", dash: "5 4" },
] as const;
const CHAR = "#1C1F24";
const MUTED = "#62666D";
const RULE = "#CBC2B0";
const SHEET = "#F6F3EC";
const MONO = "var(--font-mono), ui-monospace, monospace";

type Row = { epoch: number; train: number; stop: number };

function LineKey({ color, dash }: { color: string; dash?: string }) {
  return (
    <svg viewBox="0 0 18 4" className="h-1 w-[18px]" aria-hidden="true">
      <path d="M0 2h18" stroke={color} strokeWidth="2" strokeDasharray={dash} />
    </svg>
  );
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
    <div className="rounded-[4px] border-[1.5px] border-char bg-sheet px-3 py-2 text-xs">
      <div className="mono-label text-[10px] text-muted">Epoch {label}</div>
      {SERIES.map((s) => {
        const value = payload.find((p) => p.dataKey === s.key)?.value;
        return (
          <div key={s.key} className="mt-1 flex items-center gap-2">
            <LineKey color={s.color} dash={s.dash} />
            <span className="font-mono font-semibold tabular-nums text-char">{value?.toFixed(3)}</span>
            <span className="text-muted">{s.name}</span>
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
    <div className="border-t border-rule pt-3">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule pb-3">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted">
          {SERIES.map((s) => (
            <span key={s.key} className="flex items-center gap-2">
              <LineKey color={s.color} dash={s.dash} />
              {s.name}
            </span>
          ))}
        </div>
        <div className="flex items-center gap-1" role="group" aria-label="Fold">
          <span className="mono-label mr-1 text-muted" aria-hidden="true">
            Fold
          </span>
          {curves.map((_, i) => (
            <button
              key={i}
              type="button"
              aria-pressed={i === fold}
              aria-label={`Fold ${i + 1}`}
              onClick={() => setFold(i)}
              className={`h-9 w-9 rounded-full font-mono text-sm tabular-nums transition-colors ${
                i === fold ? "bg-char text-white" : "text-muted hover:bg-paper-2 hover:text-ink"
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
            <CartesianGrid stroke={RULE} strokeDasharray="2 4" vertical={false} />
            <XAxis
              dataKey="epoch"
              type="number"
              domain={[1, rows.length]}
              ticks={ticks}
              stroke={CHAR}
              tick={{ fill: MUTED, fontSize: 11, fontFamily: MONO }}
              label={{ value: "EPOCH", position: "insideBottomRight", offset: -4, fill: MUTED, fontSize: 10, fontFamily: MONO }}
            />
            <YAxis
              domain={[0, "auto"]}
              stroke={RULE}
              width={40}
              tick={{ fill: MUTED, fontSize: 11, fontFamily: MONO }}
              tickFormatter={(v: number) => v.toFixed(1)}
            />
            <Tooltip content={<CurveTooltip />} cursor={{ stroke: MUTED, strokeWidth: 1 }} />
            <ReferenceLine
              x={best}
              stroke={MUTED}
              strokeDasharray="2 4"
              label={{
                value: `kept: epoch ${best}`,
                position: best > rows.length / 2 ? "insideTopRight" : "insideTopLeft",
                fill: CHAR,
                fontSize: 11,
                fontFamily: MONO,
              }}
            />
            {SERIES.map((s) => (
              <Line
                key={s.key}
                dataKey={s.key}
                name={s.name}
                stroke={s.color}
                strokeWidth={2}
                strokeDasharray={s.dash}
                dot={false}
                activeDot={{ r: 4, stroke: SHEET, strokeWidth: 2 }}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <details className="mt-3 text-sm">
        <summary className="mono-label cursor-pointer text-muted hover:text-ink">
          Fold {fold + 1} as a table
        </summary>
        <div className="mt-2 max-h-64 overflow-y-auto">
          <table className="w-full text-xs tabular-nums">
            <thead className="sticky top-0 bg-paper">
              <tr className="border-b border-char text-left">
                <th className="mono-label py-1 pr-4 font-normal text-muted">Epoch</th>
                <th className="mono-label py-1 pr-4 font-normal text-muted">Training loss</th>
                <th className="mono-label py-1 font-normal text-muted">Held-back loss</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {rows.map((r) => (
                <tr key={r.epoch} className={r.epoch === best ? "bg-paper-2" : undefined}>
                  <td className="py-1 pr-4 text-char">{r.epoch}</td>
                  <td className="py-1 pr-4 text-char">{r.train.toFixed(3)}</td>
                  <td className="py-1 text-char">{r.stop.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
