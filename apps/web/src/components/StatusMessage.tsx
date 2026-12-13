import Link from "next/link";
import type { ReactNode } from "react";

/** A centred message for a region that has nothing to show: an error, or an empty result. */
export function StatusMessage({
  title,
  children,
  action,
  detail,
}: {
  title: string;
  children: ReactNode;
  action?: { href: string; label: string };
  /** The underlying error, shown small for anyone reporting a problem. */
  detail?: string;
}) {
  return (
    <div role="status" className="flex h-full min-h-[240px] w-full flex-col items-center justify-center gap-3 px-6 py-12 text-center">
      <h2 className="text-lg font-semibold text-ink">{title}</h2>
      <p className="max-w-md text-sm text-ink-light">{children}</p>
      {action && (
        <Link href={action.href} className="button-secondary mt-1">
          {action.label}
        </Link>
      )}
      {detail && <p className="max-w-md break-words font-mono text-xs text-ink-light">{detail}</p>}
    </div>
  );
}
