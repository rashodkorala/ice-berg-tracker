import Link from "next/link";
import type { ReactNode } from "react";

import { Arrow } from "@/components/Arrow";

/** A centred message for a region that has nothing to show: an error, or an empty result. */
export function StatusMessage({
  title,
  children,
  action,
  detail,
  heading: Heading = "h2",
}: {
  title: string;
  /** h1 when the message is the whole page. */
  heading?: "h1" | "h2";
  children: ReactNode;
  action?: { href: string; label: string };
  /** The underlying error, shown small for anyone reporting a problem. */
  detail?: string;
}) {
  return (
    <div role="status" className="flex h-full min-h-[240px] w-full flex-col items-center justify-center gap-3 px-6 py-12 text-center">
      <Heading className="display text-[40px] leading-[0.9] text-char">{title}</Heading>
      <p className="max-w-md text-[15px] leading-relaxed text-char">{children}</p>
      {action && (
        <Link href={action.href} className="pill-line mt-2">
          {action.label} <Arrow />
        </Link>
      )}
      {detail && <p className="mono-label max-w-md break-words text-[10px] text-muted">{detail}</p>}
    </div>
  );
}
