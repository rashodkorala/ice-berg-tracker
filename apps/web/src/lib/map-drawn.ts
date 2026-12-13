// The map announces each time its base tiles finish drawing, so the front page's transition into it
// can wait for a picture of the coast instead of an empty rectangle.
const announcer = new EventTarget();

export function announceMapDrawn(): void {
  announcer.dispatchEvent(new Event("drawn"));
}

/** Resolves the next time the map finishes drawing its tiles, or when the signal aborts. */
export function nextMapDrawn(signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      announcer.removeEventListener("drawn", done);
      signal.removeEventListener("abort", done);
      resolve();
    };
    if (signal.aborted) return done();
    announcer.addEventListener("drawn", done);
    signal.addEventListener("abort", done);
  });
}
