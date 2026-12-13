"use client";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-24 text-center">
      <h1 className="text-lg font-semibold text-ink">Something broke on this page</h1>
      <p className="max-w-md text-sm text-ink-light">
        The page hit an error while it was showing. Trying again usually works.
      </p>
      <button type="button" onClick={reset} className="button-secondary mt-1">
        Try again
      </button>
      {error.digest && <p className="font-mono text-xs text-ink-light">Error {error.digest}</p>}
    </div>
  );
}
