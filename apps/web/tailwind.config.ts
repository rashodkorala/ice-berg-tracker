import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F7F6F4",
        ink: {
          DEFAULT: "#0E1726",
          light: "#4A5465",
        },
        navy: "#1D2D5A",
        ocean: {
          DEFAULT: "#1B6B93",
          light: "#E4EEF4",
          dark: "#134B66",
        },
        border: "#E2E0DC",
        signal: "#F26B1D",
        tint: {
          ice: "#DCE4F7",
          floe: "#D6ECEE",
          lilac: "#E6DFF3",
          dawn: "#F8E2D3",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
