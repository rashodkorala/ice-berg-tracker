/**
 * The berg card's 3D plate, drawn like a technical illustration: an iceberg mesh with ink
 * outlines beside a paper-coloured 300 m container ship, on a faint grid of 50 m squares, with a
 * dimension line giving the berg's measured length.
 *
 * Only the length and footprint are the radar's. The shape is noise around an ellipse with that
 * length and width, and the height is the middle of the size class, so the plate is labelled
 * illustrative wherever it is shown.
 */
import * as THREE from "three";

import { SHIP_LENGTH_M } from "./iceberg-size";

export const INK = "#1F3A9E";
const PAPER_FILL = "#EFE8D8";
const ICE = "#FBFCFE";
const ICE_SHADE = "#B4C8DE";

/** A stable number from a berg's name, so each berg keeps its own shape between visits. */
export function seedFromString(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}

function hash(x: number, y: number, z: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7 + z * 74.7) * 43758.5453;
  return s - Math.floor(s);
}

/** Smooth value noise in [0, 1]. */
function noise(x: number, y: number, z: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const zi = Math.floor(z);
  const fade = (t: number) => t * t * (3 - 2 * t);
  const u = fade(x - xi);
  const v = fade(y - yi);
  const w = fade(z - zi);
  let r = 0;
  for (let a = 0; a < 2; a++)
    for (let b = 0; b < 2; b++)
      for (let c = 0; c < 2; c++)
        r += hash(xi + a, yi + b, zi + c) * (a ? u : 1 - u) * (b ? v : 1 - v) * (c ? w : 1 - w);
  return r;
}

/** A noise-displaced lump, lengthM along x, widthM along z, its tallest peak at heightM. */
function bergGeometry(lengthM: number, widthM: number, heightM: number, seed: number): THREE.BufferGeometry {
  const g = new THREE.IcosahedronGeometry(1, 5);
  const p = g.attributes.position;
  const v = new THREE.Vector3();
  for (let i = 0; i < p.count; i++) {
    v.fromBufferAttribute(p, i);
    let n = 0;
    let amp = 1;
    let freq = 1.3;
    for (let octave = 0; octave < 5; octave++) {
      n += (noise(v.x * freq + seed, v.y * freq, v.z * freq) - 0.5) * amp;
      amp *= 0.55;
      freq *= 2.2;
    }
    v.multiplyScalar(1 + n * 0.5);
    if (v.y < 0) v.y *= 0.08; // the waterline is the specimen's base
    const up = Math.max(0, v.y);
    // A few ridges rise out of the mass, and the sides taper toward the top.
    const ridge = Math.pow(noise(v.x * 1.6 + seed * 2, 0, v.z * 1.6), 2.2) * 1.4;
    v.y = up * (0.55 + ridge);
    const taper = 1 - Math.min(0.45, up * 0.5);
    p.setXYZ(i, ((v.x * taper) * lengthM) / 2, v.y, ((v.z * taper) * widthM) / 2);
  }
  // The tallest point stands at the class height, so the model matches the caption.
  g.computeBoundingBox();
  g.scale(1, heightM / g.boundingBox!.max.y, 1);
  const flat = g.toNonIndexed();
  g.dispose();
  flat.computeVertexNormals();
  // Faces that look up are bright, faces that look sideways or down take the blue shade.
  const normals = flat.attributes.normal;
  const colours: number[] = [];
  const ice = new THREE.Color(ICE);
  const shade = new THREE.Color(ICE_SHADE);
  for (let i = 0; i < normals.count; i++) {
    const c = ice.clone().lerp(shade, THREE.MathUtils.clamp(0.6 - normals.getY(i) * 0.7, 0, 1));
    colours.push(c.r, c.g, c.b);
  }
  flat.setAttribute("color", new THREE.Float32BufferAttribute(colours, 3));
  return flat;
}

/** A mesh with its hard edges drawn in ink. */
function inked(geom: THREE.BufferGeometry, fill: THREE.Material, edgeOpacity: number, angleDeg = 20): THREE.Group {
  const g = new THREE.Group();
  g.add(new THREE.Mesh(geom, fill));
  const edges = new THREE.LineBasicMaterial({ color: INK, transparent: true, opacity: edgeOpacity });
  g.add(new THREE.LineSegments(new THREE.EdgesGeometry(geom, angleDeg), edges));
  return g;
}

/** A 300 m container ship, bow toward +x: hull, six container stacks and the bridge aft. */
function ship(): THREE.Group {
  const g = new THREE.Group();
  const paper = new THREE.MeshStandardMaterial({ color: PAPER_FILL, roughness: 1, flatShading: true });
  const half = SHIP_LENGTH_M / 2;
  const hull = new THREE.Shape(
    [[-half, -20], [112, -20], [half, 0], [112, 20], [-half, 20]].map(([x, y]) => new THREE.Vector2(x, y)),
  );
  const hullGeom = new THREE.ExtrudeGeometry(hull, { depth: 16, bevelEnabled: false });
  hullGeom.rotateX(-Math.PI / 2);
  g.add(inked(hullGeom, paper, 0.9));
  const box = (x: number, len: number, h: number, w = 34) => {
    const b = new THREE.BoxGeometry(len, h, w);
    b.translate(x, 16 + h / 2, 0);
    g.add(inked(b, paper, 0.75));
  };
  for (const [x, h] of [[-98, 14], [-62, 20], [-26, 17], [10, 22], [46, 15], [82, 18]]) box(x, 32, h);
  box(-134, 18, 38, 36); // the bridge
  return g;
}

/** A point the plate labels in HTML, in the plate's own coordinates. */
export interface PlateMark {
  key: "length" | "ship";
  at: THREE.Vector3;
}

export interface Plate {
  /** Turn this group to rotate the plate. */
  world: THREE.Group;
  lights: THREE.Object3D[];
  marks: PlateMark[];
  dispose: () => void;
}

const GRID_SQUARE_M = 50;

export function buildPlate({ lengthM, widthM, heightM, seed }: {
  lengthM: number;
  widthM: number;
  heightM: number;
  seed: number;
}): Plate {
  const world = new THREE.Group();
  // Offsets were drawn for a 480 m berg; they grow with longer bergs so the labels stay clear.
  const k = Math.max(lengthM, SHIP_LENGTH_M) / 480;

  const iceMaterial = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9, flatShading: true });
  world.add(inked(bergGeometry(lengthM, widthM, heightM, (seed % 1000) / 100), iceMaterial, 0.28, 24));

  // A square grid about twice the scene's length, in whole 50 m squares.
  const gridSize = Math.ceil((Math.max(lengthM, SHIP_LENGTH_M) * 2.1) / GRID_SQUARE_M) * GRID_SQUARE_M;
  const grid = new THREE.GridHelper(gridSize, gridSize / GRID_SQUARE_M, INK, INK);
  const gridMaterial = grid.material as THREE.Material;
  gridMaterial.transparent = true;
  gridMaterial.opacity = 0.13;
  world.add(grid);

  const shipZ = widthM / 2 + 75 * k;
  const s = ship();
  s.position.z = shipZ;
  world.add(s);

  // The dimension line along the far side, with end ticks.
  const z = -(widthM / 2 + 45 * k);
  const lineMaterial = new THREE.LineBasicMaterial({ color: INK });
  const segment = (a: THREE.Vector3, b: THREE.Vector3) =>
    world.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), lineMaterial));
  segment(new THREE.Vector3(-lengthM / 2, 1, z), new THREE.Vector3(lengthM / 2, 1, z));
  for (const x of [-lengthM / 2, lengthM / 2])
    segment(new THREE.Vector3(x, 1, z - 14 * k), new THREE.Vector3(x, 1, z + 14 * k));

  const hemisphere = new THREE.HemisphereLight("#ffffff", "#9aabc0", 1.9);
  const sun = new THREE.DirectionalLight("#fff6e8", 2.2);
  sun.position.set(-1, 1.6, 0.8);

  return {
    world,
    lights: [hemisphere, sun],
    marks: [
      { key: "length", at: new THREE.Vector3(0, 1, z - 34 * k) },
      { key: "ship", at: new THREE.Vector3(0, 75, shipZ) },
    ],
    dispose: () => {
      world.traverse((o) => {
        if (o instanceof THREE.Mesh || o instanceof THREE.LineSegments || o instanceof THREE.Line) {
          o.geometry.dispose();
          const materials = Array.isArray(o.material) ? o.material : [o.material];
          materials.forEach((m: THREE.Material) => m.dispose());
        }
      });
    },
  };
}
