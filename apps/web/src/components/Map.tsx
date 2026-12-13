"use client";

import dynamic from "next/dynamic";

import type { Iceberg } from "@/lib/types";

const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full w-full items-center justify-center bg-[#e8e8e8]">
      <p className="text-sm text-ink-light">Loading the map</p>
    </div>
  ),
});

export function Map({ icebergs }: { icebergs: Iceberg[] }) {
  return <MapView icebergs={icebergs} />;
}
