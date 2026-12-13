/**
 * The pill buttons' arrow, drawn rather than typed: Google Sans has no arrow glyph, so a typed
 * one falls back to whatever face the platform has.
 */
export function Arrow() {
  return (
    <svg viewBox="0 0 14 10" width="13" height="10" aria-hidden="true" className="shrink-0">
      <path d="M1 5h11M8 1.5 11.5 5 8 8.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
