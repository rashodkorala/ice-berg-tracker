import localFont from "next/font/local";

// Google Sans and Google Sans Code, self-hosted because next/font/google in Next 15 does not
// list them yet. Both are the Latin variable-weight files Google Fonts serves, under the SIL
// Open Font License 1.1 (src/fonts/OFL-*.txt).
export const googleSans = localFont({
  src: "../fonts/GoogleSans-latin-wght.woff2",
  weight: "400 700",
  style: "normal",
  variable: "--font-sans",
  display: "swap",
});

export const googleSansCode = localFont({
  src: "../fonts/GoogleSansCode-latin-wght.woff2",
  weight: "400 600",
  style: "normal",
  variable: "--font-mono",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  fallback: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
});
