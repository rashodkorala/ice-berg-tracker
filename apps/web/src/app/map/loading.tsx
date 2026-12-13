import { AtlasHeader, MapArea } from "@/components/AtlasHeader";

// The map page's shape while the scan loads, so nothing jumps when it arrives.
export default function Loading() {
  return (
    <div className="flex flex-col min-[640px]:h-[calc(100dvh-var(--nav-h))]">
      <AtlasHeader summary={<span role="status">Loading the latest scan.</span>} />
      <MapArea />
    </div>
  );
}
