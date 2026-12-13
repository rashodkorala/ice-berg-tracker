"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { startTransition, useLayoutEffect, useRef, type ReactNode } from "react";

// The old page stays frozen on screen until /map is in the DOM, which is the map's loading shell
// at once when it is prefetched. If it takes longer than this, the turn plays into whatever is on screen.
const ROUTE_COMMIT_LIMIT_MS = 2000;

// Every link on the front page shares one turn: a click while one plays changes nothing.
let turning = false;

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function wantsPlainNavigation(): boolean {
  return !document.startViewTransition || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * A link to the map that turns the front page's coast chart into the map with a view transition.
 * Modified clicks, unsupported browsers and reduced motion get the plain link.
 */
export function ToMapLink({ className, children }: { className?: string; children: ReactNode }) {
  const router = useRouter();
  const resolveFrontPageLeft = useRef<(() => void) | null>(null);

  // The front page unmounts in the commit that puts /map in the DOM.
  useLayoutEffect(() => () => resolveFrontPageLeft.current?.(), []);

  function turnToMap(navigation: { preventDefault(): void }) {
    if (wantsPlainNavigation()) return;
    navigation.preventDefault();
    if (turning) return;
    turning = true;

    const frontPageLeft = new Promise<void>((resolve) => {
      resolveFrontPageLeft.current = resolve;
    });
    const root = document.documentElement;
    // Names the chart and the map page (globals.css) for this transition only.
    root.dataset.transition = "to-map";

    const transition = document.startViewTransition(async () => {
      startTransition(() => router.push("/map"));
      // No wait for the map's tiles: the new picture is live, so the map draws in during the turn.
      await Promise.race([frontPageLeft, delay(ROUTE_COMMIT_LIMIT_MS)]);
    });

    const settle = () => {
      delete root.dataset.transition;
      turning = false;
    };
    transition.finished.then(settle, settle);
    // A skipped transition rejects `ready`; the update callback, and so the navigation, still runs.
    transition.ready.catch(() => {});
  }

  return (
    <Link href="/map" className={className} onNavigate={turnToMap}>
      {children}
    </Link>
  );
}
