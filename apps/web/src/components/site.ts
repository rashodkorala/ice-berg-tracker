/** The site's sections, in nav order: the navbar and the footer's Explore column both list them. */
export const SECTIONS = [
  { href: "/map", label: "Map" },
  { href: "/dashboard", label: "Weekly report" },
  { href: "/about", label: "About" },
] as const;

export const BRAND = "Iceberg Observatory";

export const TAGLINE = "A satellite survey of icebergs along the coast of Newfoundland and Labrador, updated every day.";
