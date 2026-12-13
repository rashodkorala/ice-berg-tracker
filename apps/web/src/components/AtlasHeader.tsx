import type { ReactNode } from "react";

/** The atlas header: the title, what the scan holds, and the key. */
export function AtlasHeader({ summary, aside }: { summary: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3 border-b-[1.5px] border-char px-[18px] pb-4 pt-2 min-[761px]:px-10">
      <div className="min-w-0">
        <h1 className="display text-[40px] leading-[0.9] text-char min-[761px]:text-[48px]">Atlas</h1>
        <p className="mt-2 max-w-2xl text-[15px] leading-snug text-char">{summary}</p>
      </div>
      {aside}
    </div>
  );
}
