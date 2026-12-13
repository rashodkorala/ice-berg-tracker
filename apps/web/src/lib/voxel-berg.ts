/**
 * An illustrative block model of an iceberg above the waterline: an elliptical footprint of the
 * given length and width, rising to the given height. Only the outline's size can come from
 * data; the shape is drawn from a seed so each berg looks its own but stays the same on reload.
 */

export interface Voxel {
  /** Grid cell, with x along the length, z across it, and y up from the waterline. */
  x: number;
  y: number;
  z: number;
  /** 0 at the waterline to 1 at the summit, for shading. */
  height: number;
}

export interface VoxelBergModel {
  /** Edge of one block, in metres. */
  blockM: number;
  /** How far the bottom layer sits below the waterline, in metres. */
  sinkM: number;
  cellsX: number;
  cellsZ: number;
  voxels: Voxel[];
}

export interface VoxelBergInput {
  lengthM: number;
  widthM: number;
  heightM: number;
  seed: number;
  cellsAlongLength?: number;
}

/** A stable seed from a string, so a berg's name always gives the same shape. */
export function seedFromString(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}

function random(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function buildVoxelBerg({
  lengthM,
  widthM,
  heightM,
  seed,
  cellsAlongLength = 24,
}: VoxelBergInput): VoxelBergModel {
  const rand = random(seed);
  const blockM = lengthM / cellsAlongLength;
  const cellsX = cellsAlongLength;
  const cellsZ = Math.max(1, Math.round(widthM / blockM));
  // The bottom layer straddles the waterline, so a one-block rim reads as the berg's foot at
  // sea level rather than a raised shelf; the summit still stands heightM above the water.
  const sinkM = blockM * 0.6;
  const peakCells = Math.max(1, Math.round((heightM + sinkM) / blockM));

  // A ragged rim: the ellipse's radius wobbles with a few low-frequency waves.
  const waves = [1, 2, 3].map((k) => ({ k: k + 1, phase: rand() * Math.PI * 2, amp: 0.07 / k }));
  const rim = (angle: number) => 1 + waves.reduce((sum, w) => sum + w.amp * Math.sin(w.k * angle + w.phase), 0);

  // One or two summits, off centre, so the profile is a pinnacle or a saddle rather than a dome.
  const summits = [
    { u: (rand() - 0.5) * 0.6, w: (rand() - 0.5) * 0.5, weight: 1 },
    { u: (rand() - 0.5) * 1.1, w: (rand() - 0.5) * 0.8, weight: 0.45 + rand() * 0.35 },
  ];

  const columns: number[][] = [];
  let tallest = 0;
  for (let i = 0; i < cellsX; i++) {
    columns.push([]);
    for (let j = 0; j < cellsZ; j++) {
      const u = ((i + 0.5) / cellsX) * 2 - 1;
      const w = cellsZ === 1 ? 0 : ((j + 0.5) / cellsZ) * 2 - 1;
      const r = Math.hypot(u, w) / rim(Math.atan2(w, u));
      if (r > 1) {
        columns[i].push(0);
        continue;
      }
      const rise = Math.max(
        ...summits.map((s) => s.weight * Math.max(0, 1 - Math.hypot(u - s.u, w - s.w) / 1.8) ** 1.3),
      );
      // Steep sides near the rim, so the berg stands out of the water instead of spreading thin.
      const rimDrop = 1 - r ** 6;
      const raw = (0.1 + rise * 0.9) * rimDrop * (0.9 + (rand() - 0.5) * 0.3) + 0.001;
      columns[i].push(raw);
      tallest = Math.max(tallest, raw);
    }
  }

  const heights = columns.map((col) =>
    col.map((raw) => (raw === 0 ? 0 : Math.max(1, Math.round((raw / tallest) * peakCells)))),
  );
  const at = (i: number, j: number) => heights[i]?.[j] ?? 0;

  // Keep only blocks with a face in the open: a column's top, or a side above a lower neighbour.
  const voxels: Voxel[] = [];
  for (let i = 0; i < cellsX; i++) {
    for (let j = 0; j < cellsZ; j++) {
      const h = heights[i][j];
      const lowestNeighbour = Math.min(at(i - 1, j), at(i + 1, j), at(i, j - 1), at(i, j + 1));
      for (let y = Math.min(lowestNeighbour, h - 1); y < h; y++) {
        voxels.push({ x: i, y, z: j, height: peakCells === 1 ? 1 : y / (peakCells - 1) });
      }
    }
  }

  return { blockM, sinkM, cellsX, cellsZ, voxels };
}
