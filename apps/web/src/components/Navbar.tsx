"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { BRAND, SECTIONS } from "@/components/site";

/** The orange "you are here" mark, hung to the left of the current section's label. */
function HereMark({ current }: { current: boolean }) {
  if (!current) return null;
  return (
    <span aria-hidden="true" className="absolute -left-3 top-1/2 h-1.5 w-1.5 -translate-y-1/2 rounded-full bg-accent" />
  );
}

export function Navbar() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  return (
    // Transparent and above the page, so the landing chart can run underneath it.
    <header className="relative z-20" data-site-nav>
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-30 focus:rounded-full focus:bg-char focus:px-4 focus:py-2 focus:text-sm focus:text-white"
      >
        Skip to content
      </a>
      <div className="flex h-[var(--nav-h)] items-center justify-between px-[18px] min-[761px]:px-10">
        <Link href="/" className="flex min-h-11 items-center gap-2.5 text-char">
          <BrandMark />
          <span className="font-mono text-xs font-semibold uppercase tracking-[0.16em]">{BRAND}</span>
        </Link>

        <nav aria-label="Main" className="hidden items-center gap-7 min-[761px]:flex">
          {SECTIONS.map((section) => {
            const current = pathname === section.href;
            return (
              <Link
                key={section.href}
                href={section.href}
                aria-current={current ? "page" : undefined}
                className="mono-label relative flex min-h-11 items-center text-char transition-colors hover:text-ink"
              >
                <HereMark current={current} />
                {section.label}
              </Link>
            );
          })}
        </nav>

        <button
          type="button"
          className="mono-label -mr-2 flex min-h-11 items-center px-2 text-char min-[761px]:hidden"
          aria-expanded={open}
          aria-controls="phone-menu"
          onClick={() => setOpen(!open)}
        >
          {open ? "Close" : "Menu"}
        </button>
      </div>

      {open && (
        <nav
          id="phone-menu"
          aria-label="Main"
          className="absolute inset-x-0 top-full border-y-[1.5px] border-char bg-paper px-[18px] pb-3 min-[761px]:hidden"
        >
          <ul>
            {SECTIONS.map((section) => {
              const current = pathname === section.href;
              return (
                <li key={section.href} className="border-b border-rule last:border-b-0">
                  <Link
                    href={section.href}
                    aria-current={current ? "page" : undefined}
                    onClick={() => setOpen(false)}
                    className="mono-label relative ml-3 flex min-h-12 items-center text-char"
                  >
                    <HereMark current={current} />
                    {section.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
      )}
    </header>
  );
}
