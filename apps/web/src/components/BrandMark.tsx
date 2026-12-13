/** The site's mark: a berg standing on the waterline, in the current text colour. */
export function BrandMark({ className = "h-[22px] w-[22px]" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <path
        d="M3 15h18M6 15l3-6 2 2 2-5 3 5 2-2 2 6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path d="M5 18h14M8 21h8" stroke="currentColor" strokeWidth="1.8" />
    </svg>
  );
}
