"use client";

import dynamic from "next/dynamic";
import { useCallback, useMemo, useState } from "react";

import type { BergCardNav } from "@/components/berg-card/BergCard";
import { formatArea, formatDate, formatLatLon } from "@/lib/format";
import { bergSize, formatLength } from "@/lib/iceberg-size";
import type { Iceberg } from "@/lib/types";

const BergCard = dynamic(() => import("@/components/berg-card/BergCard"), {
  ssr: false,
});

/** The report's largest-bergs table. Each row opens the berg's card, which steps through the list. */
export function LargestIcebergs({ icebergs }: { icebergs: Iceberg[] }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const close = useCallback(() => setOpenIndex(null), []);
  const nav = useMemo<BergCardNav | undefined>(
    () =>
      openIndex == null
        ? undefined
        : {
            position: openIndex + 1,
            total: icebergs.length,
            onPrevious: () => setOpenIndex(Math.max(openIndex - 1, 0)),
            onNext: () => setOpenIndex(Math.min(openIndex + 1, icebergs.length - 1)),
          },
    [openIndex, icebergs.length],
  );

  return (
    <>
      <div className="mt-5 overflow-x-auto">
        <table className="w-full text-[15px] tabular-nums">
          <thead>
            <tr className="border-b-[1.5px] border-char text-left">
              <th className="mono-label py-3 pr-4 font-normal text-muted">Iceberg</th>
              <th className="mono-label px-4 py-3 text-right font-normal text-muted">Footprint</th>
              <th className="mono-label px-4 py-3 text-right font-normal text-muted">Length</th>
              <th className="mono-label hidden px-4 py-3 font-normal text-muted md:table-cell">Seen</th>
              <th className="mono-label hidden py-3 pl-4 font-normal text-muted lg:table-cell">Position</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {icebergs.map((berg, i) => {
              const obs = berg.latest_observation!;
              const size = bergSize(obs);
              return (
                // The whole row is a target for the pointer; the button inside it is the one for keyboards.
                <tr key={berg.name} onClick={() => setOpenIndex(i)} className="group cursor-pointer hover:bg-[#e8e1d2]/50">
                  <td className="py-3 pr-4">
                    <button
                      type="button"
                      aria-label={`${size.sizeClass?.name ?? "Iceberg"} ${berg.name}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        setOpenIndex(i);
                      }}
                      className="text-left font-semibold text-char underline decoration-rule underline-offset-4 group-hover:decoration-char"
                    >
                      {size.sizeClass?.name ?? "Iceberg"}
                    </button>
                    <div className="mono-label mt-1 break-all text-[10px] text-muted">{berg.name}</div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-char">{formatArea(obs.area_sqnm)}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-char">
                    {size.lengthM != null ? formatLength(size.lengthM) : "Not measured"}
                  </td>
                  <td className="hidden whitespace-nowrap px-4 py-3 text-muted md:table-cell">
                    {formatDate(obs.observed_at)}
                  </td>
                  <td className="hidden whitespace-nowrap py-3 pl-4 text-muted lg:table-cell">
                    {formatLatLon(obs.latitude, obs.longitude)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <BergCard iceberg={openIndex == null ? null : icebergs[openIndex]} onClose={close} nav={nav} />
    </>
  );
}
