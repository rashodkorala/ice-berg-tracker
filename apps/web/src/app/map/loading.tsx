import { AtlasHeader } from "@/components/AtlasHeader";

// The atlas's shape while the scan loads, so nothing jumps when it arrives.
export default function Loading() {
  return (
    <div className="flex flex-col min-[640px]:h-[calc(100dvh-var(--nav-h))]">
      <AtlasHeader summary={<span role="status">Loading the latest scan.</span>} />
      <div className="h-[72dvh] min-h-[420px] w-full bg-paper-2 min-[640px]:h-auto min-[640px]:flex-1" />
    </div>
  );
}
