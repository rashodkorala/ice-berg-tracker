"use client";

import dynamic from "next/dynamic";

// three.js loads after the page is interactive; until then, and without WebGL, the sky colour
// behind the canvas is the backdrop.
const HeroScene = dynamic(() => import("./HeroScene"), { ssr: false, loading: () => null });

export function HeroBackdrop() {
  return (
    <div className="h-[42vh] min-h-[280px] w-full bg-gradient-to-b from-[#e9eef5] to-[#dfe6f0] sm:h-[52vh] sm:max-h-[600px]">
      <HeroScene />
    </div>
  );
}
