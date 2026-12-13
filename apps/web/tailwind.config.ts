import type { Config } from "tailwindcss";

// The field journal palette and type (docs/design/field-journal.md). Keep every colour here.
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: { DEFAULT: "#F1ECE1", 2: "#E8E1D2" },
        sheet: "#F6F3EC",
        ink: { DEFAULT: "#1F3A9E", soft: "rgba(31, 58, 158, 0.45)" },
        char: "#1C1F24",
        muted: "#62666D",
        rule: "#CBC2B0",
        accent: "#E0532C",
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
        display: ["var(--font-display)", "var(--font-sans)", "sans-serif"],
      },
    },
  },
  plugins: [],
};

export default config;
