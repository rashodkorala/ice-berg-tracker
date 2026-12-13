"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { startTransition, useEffect, type ReactNode } from "react";
import { preconnect } from "react-dom";

import { loadMapView } from "@/components/Map";
import { nextMapDrawn } from "@/lib/map-drawn";
import { MAP_TILE_ORIGIN } from "@/lib/map-tiles";

// From the click, the front page stays frozen on screen until the map has drawn, so the wait is capped:
// with the map preloaded it draws well inside this; without, the turn lands on the map page as it is at
// the cap, and the scan and tiles fill the map area during and after the turn.
const MAP_DRAWN_LIMIT_MS = 600;

// Every link on the front page shares one turn: a click while one plays changes nothing.
let turning = false;

function wantsPlainNavigation(): boolean {
  return !document.startViewTransition || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * A link to the map that turns the front page's coast chart into the map with a view transition.
 * Modified clicks, unsupported browsers and reduced motion get the plain link.
 */
export function ToMapLink({
  className,
  preloadsMapPage = false,
  children,
}: {
  className?: string;
  /**
   * Downloads the whole map page, scan included, so the turn can land on the drawn map. One link per page:
   * links to the same page share what one downloads, but two asking at once each download it.
   */
  preloadsMapPage?: boolean;
  children: ReactNode;
}) {
  const router = useRouter();

  useEffect(() => {
    preconnect(MAP_TILE_ORIGIN);
    loadMapView().catch(() => {
      // Nothing to recover: the map page loads the same code itself and shows its own failure.
    });
  }, []);

  function turnToMap(navigation: { preventDefault(): void }) {
    if (wantsPlainNavigation()) return;
    navigation.preventDefault();
    if (turning) return;
    turning = true;

    const stopWaiting = new AbortController();
    // Listen before navigating, so a map that draws quickly is not missed.
    const mapDrawn = nextMapDrawn(stopWaiting.signal);
    const root = document.documentElement;
    // Names the chart and the map area (globals.css) for this transition only.
    root.dataset.transition = "to-map";

    const transition = document.startViewTransition(async () => {
      startTransition(() => router.push("/map"));
      setTimeout(() => stopWaiting.abort(), MAP_DRAWN_LIMIT_MS);
      await mapDrawn;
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
    // `prefetch` true downloads the page with its data; left out, only what renders before the data.
    <Link href="/map" prefetch={preloadsMapPage || undefined} className={className} onNavigate={turnToMap}>
      {children}
    </Link>
  );
}
