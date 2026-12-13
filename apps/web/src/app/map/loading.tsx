// The map page's shape while the scan loads, so nothing jumps when it arrives.
export default function Loading() {
  return (
    <div className="flex flex-col sm:h-[calc(100dvh-3.5rem)]">
      <div className="border-b border-border px-4 py-3 sm:px-6">
        <h1 className="text-lg font-semibold tracking-tight">Iceberg map</h1>
        <p role="status" className="text-sm text-ink-light">
          Loading the latest scan
        </p>
      </div>
      <div className="h-[72dvh] min-h-[420px] w-full bg-[#e8e8e8] sm:h-auto sm:flex-1" />
    </div>
  );
}
