/**
 * What a detection says about an iceberg's size, and what can only be estimated.
 *
 * Copernicus gives each detection a length and a footprint area from radar. Radar does not
 * measure height, so the height range comes from the International Ice Patrol's North Atlantic
 * size categories, which pair a waterline length with a typical height above water:
 * U.S. Coast Guard Navigation Center, "Iceberg Formation", table "Iceberg Size"
 * (https://www.navcen.uscg.gov/sites/default/files/pdf/iip/Iceberg_Formation.pdf).
 * IIP classes a berg by length or height; only length is known here.
 */

const METRES_PER_NM = 1852;
const SQ_METRES_PER_SQ_NM = METRES_PER_NM * METRES_PER_NM;

export interface SizeClass {
  /** "Medium iceberg", "Bergy bit". */
  name: string;
  /** "Medium", "Bergy bit": for chart axes. */
  shortName: string;
  /** Longest length in the class, in whole metres; null for the open-ended last class. */
  maxLengthM: number | null;
  minHeightM: number;
  /** Null for the open-ended last class. */
  maxHeightM: number | null;
  /** Height the illustrative 3D model is drawn at. */
  modelHeightM: number;
}

// The IIP table, in order of length. IIP gives whole-metre ranges (growler under 5 m, small
// 15 to 60 m, medium 61 to 120 m), so a length is rounded to the metre before it is classed.
// IIP lists "Large" as 46 to 76 m high and "Very large" as
// more than 75 m; both are kept as published. "Very large" has no upper bound, so its model is
// drawn at 100 m: tall for the North Atlantic, where IIP calls bergs over 1 km long unusual.
export const SIZE_CLASSES: readonly SizeClass[] = [
  { name: "Growler", shortName: "Growler", maxLengthM: 4, minHeightM: 0, maxHeightM: 1, modelHeightM: 0.5 },
  { name: "Bergy bit", shortName: "Bergy bit", maxLengthM: 14, minHeightM: 1, maxHeightM: 5, modelHeightM: 3 },
  { name: "Small iceberg", shortName: "Small", maxLengthM: 60, minHeightM: 5, maxHeightM: 15, modelHeightM: 10 },
  { name: "Medium iceberg", shortName: "Medium", maxLengthM: 120, minHeightM: 16, maxHeightM: 45, modelHeightM: 30.5 },
  { name: "Large iceberg", shortName: "Large", maxLengthM: 200, minHeightM: 46, maxHeightM: 76, modelHeightM: 61 },
  { name: "Very large iceberg", shortName: "Very large", maxLengthM: null, minHeightM: 75, maxHeightM: null, modelHeightM: 100 },
];

/** The IIP class for a waterline length; null when the length was not measured. */
export function sizeClassForLength(lengthM: number | null): SizeClass | null {
  if (lengthM == null || !(lengthM > 0)) return null;
  const metres = Math.round(lengthM);
  return SIZE_CLASSES.find((c) => c.maxLengthM == null || metres <= c.maxLengthM) ?? null;
}

/** The class's typical height above water: "About 16 to 45 m", "More than 75 m". */
export function formatHeightRange(c: SizeClass): string {
  if (c.maxHeightM == null) return `More than ${c.minHeightM} m`;
  if (c.minHeightM === 0) return `Less than ${c.maxHeightM} m`;
  return `About ${c.minHeightM} to ${c.maxHeightM} m`;
}

export function nmToMetres(nm: number | null | undefined): number | null {
  return nm != null && nm > 0 ? nm * METRES_PER_NM : null;
}

export function sqnmToSqMetres(sqnm: number | null | undefined): number | null {
  return sqnm != null && sqnm > 0 ? sqnm * SQ_METRES_PER_SQ_NM : null;
}

export interface Footprint {
  /** Measured by radar. */
  lengthM: number;
  /** Not measured: the width of an ellipse with the measured length and area. */
  widthM: number;
  areaM2: number;
}

/**
 * The berg's outline drawn as an ellipse with the measured length and area, the simplest
 * shape that honours both. Null unless both were measured.
 */
export function footprintFor(lengthM: number | null, areaM2: number | null): Footprint | null {
  if (lengthM == null || areaM2 == null) return null;
  // Length is the longest dimension, so the width never exceeds it.
  const widthM = Math.min(lengthM, (4 * areaM2) / (Math.PI * lengthM));
  return { lengthM, widthM, areaM2 };
}

/** Length of the container ship the 3D view draws for scale. */
export const SHIP_LENGTH_M = 300;

// A football pitch at FIFA's recommended size, 105 by 68 m.
const PITCH_M2 = 105 * 68;

/** "about half a football pitch", "about 3 football pitches". */
export function pitchComparison(areaM2: number): string {
  const pitches = areaM2 / PITCH_M2;
  if (pitches < 0.15) return "less than a sixth of a football pitch";
  if (pitches < 0.375) return "about a quarter of a football pitch";
  if (pitches < 0.75) return "about half a football pitch";
  if (pitches < 1.5) return "about one football pitch";
  return `about ${Math.round(pitches)} football pitches`;
}

/** "85 m", "1.2 km". */
export function formatLength(m: number): string {
  return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`;
}

export interface BergSize {
  lengthM: number | null;
  areaM2: number | null;
  sizeClass: SizeClass | null;
  footprint: Footprint | null;
}

/** Everything the berg card and the 3D view show about size, from one detection's fields. */
export function bergSize(obs: { length_nm?: number | null; area_sqnm: number | null }): BergSize {
  const lengthM = nmToMetres(obs.length_nm);
  const areaM2 = sqnmToSqMetres(obs.area_sqnm);
  return {
    lengthM,
    areaM2,
    sizeClass: sizeClassForLength(lengthM),
    footprint: footprintFor(lengthM, areaM2),
  };
}
