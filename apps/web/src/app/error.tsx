"use client";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-24 text-center">
      <h1 className="display text-[40px] leading-[0.9] text-char">Something broke on this page</h1>
      <p className="max-w-md text-[15px] leading-relaxed text-char">
        The page hit an error while it was showing. Trying again usually works.
      </p>
      <button type="button" onClick={reset} className="pill-line mt-2">
        Try again
      </button>
      {error.digest && <p className="mono-label text-[10px] text-muted">Error {error.digest}</p>}
    </div>
  );
}
