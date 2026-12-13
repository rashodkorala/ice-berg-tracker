/**
 * Where each town's label goes on the landing chart, so no label covers one of this week's bergs.
 * Everything here is in CSS pixels on the chart: the bergs change every week, so each label tries a
 * few spots around its town and takes the first one that is clear.
 */

/** A label spot, from the town's marker: the leader runs dx across, then dy down, to the label. */
export interface LabelSpot {
  dx: number;
  dy: number;
  /** Which side of the leader's end the text runs to. */
  side: "right" | "left";
}

export interface TownMark {
  x: number;
  y: number;
  name: string;
  /** The smaller second line (coordinates, or Torbay's note), or null on small charts. */
  sub: string | null;
  /** Spots to try, nearest tier first. The very first is the town's usual spot and the fallback. */
  spots: LabelSpot[][];
}

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

// Measured on the chart's mono face: 12px names and 10px coordinates, both with 0.1em tracking.
const NAME_PX_PER_CHAR = 8.4;
const SUB_PX_PER_CHAR = 7;
// The gap between the leader's end and the text, and the paper halo drawn around the text.
const TEXT_GAP_PX = 5;
const HALO_PX = 2;
const TOWN_HALF_PX = 3.5;

/**
 * Spots to try around a town in two tiers: its usual spot, one step above, one below and mirrored to
 * the left; then, further out, two steps above and below.
 */
export function spotsAround(usual: { dx: number; dy: number }, small: boolean): LabelSpot[][] {
  // A full label (name and coordinates) is about 30px tall; a small chart's label is one 15px line.
  const step = small ? 18 : 32;
  return [
    [
      { ...usual, side: "right" },
      { dx: usual.dx, dy: usual.dy - step, side: "right" },
      { dx: usual.dx, dy: usual.dy + step, side: "right" },
      { dx: -usual.dx, dy: usual.dy, side: "left" },
    ],
    [
      { dx: usual.dx, dy: usual.dy - 2 * step, side: "right" },
      { dx: usual.dx, dy: usual.dy + 2 * step, side: "right" },
    ],
  ];
}

/** The boxes a town's label covers at a spot: its leader, then its name and its second line. */
function footprint(town: TownMark, spot: LabelSpot): { leader: Box[]; text: Box[] } {
  const { x, y } = town;
  const sign = spot.side === "right" ? 1 : -1;
  const endX = x + spot.dx;
  const textX = endX + sign * TEXT_GAP_PX;
  const span = (width: number) =>
    spot.side === "right" ? { left: textX - HALO_PX, right: textX + width + HALO_PX } : { left: textX - width - HALO_PX, right: textX + HALO_PX };
  const leader: Box[] = [
    { left: Math.min(x + sign * TOWN_HALF_PX, endX), right: Math.max(x + sign * TOWN_HALF_PX, endX), top: y - 0.5, bottom: y + 0.5 },
    { left: endX - 0.5, right: endX + 0.5, top: Math.min(y, y + spot.dy), bottom: Math.max(y, y + spot.dy) },
  ];
  // The name's baseline sits 4px below the leader's end; the second line's 19px below.
  const text: Box[] = [{ ...span(town.name.length * NAME_PX_PER_CHAR), top: y + spot.dy - 7 - HALO_PX, bottom: y + spot.dy + 8 + HALO_PX }];
  if (town.sub) {
    text.push({ ...span(town.sub.length * SUB_PX_PER_CHAR), top: y + spot.dy + 10 - HALO_PX, bottom: y + spot.dy + 23 + HALO_PX });
  }
  return { leader, text };
}

const allOf = (f: { leader: Box[]; text: Box[] }) => [...f.leader, ...f.text];

const overlaps = (a: Box, b: Box) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/**
 * Pick a spot for every town's label, north to south. A spot is clear when its label covers no berg,
 * no town marker, no label already placed and no other town's usual spot, and stays inside the chart
 * and, when page text is laid over the chart, inside the free middle column.
 * Tier by tier, the first spot clear for both its leader and its text wins, then the first whose text
 * alone is clear: a berg right beside its town crosses every leader, and a covered stretch of leader
 * matters less than covered words or a label set far from its town. When no spot is clear the town
 * keeps its usual one: the bergs are drawn over the labels, so they still show.
 */
export function placeTownLabels(
  towns: TownMark[],
  bergs: { x: number; y: number; r: number }[],
  chart: { w: number; h: number },
  free: Box | null,
): LabelSpot[] {
  const fixed: Box[] = [
    ...bergs.map((b) => ({ left: b.x - b.r, right: b.x + b.r, top: b.y - b.r, bottom: b.y + b.r })),
    ...towns.map((t) => ({ left: t.x - TOWN_HALF_PX, right: t.x + TOWN_HALF_PX, top: t.y - TOWN_HALF_PX, bottom: t.y + TOWN_HALF_PX })),
  ];
  const placed: Box[] = [];
  return towns.map((town, i) => {
    const unplacedUsual = towns.slice(i + 1).flatMap((t) => allOf(footprint(t, t.spots[0][0])));
    const blockers = [...fixed, ...placed, ...unplacedUsual];
    const isFree = (box: Box) => !blockers.some((b) => overlaps(box, b));
    // Only the words must stay inside. Where the fit already sets a town's usual words past the free
    // column's edge (near the page text on the narrowest wide screens), other spots may reach as far.
    const usualSpot = town.spots[0][0];
    const usual = footprint(town, usualSpot).text;
    const inside: Box = free
      ? {
          left: Math.max(0, Math.min(free.left, ...usual.map((b) => b.left))),
          right: Math.min(chart.w, Math.max(free.right, ...usual.map((b) => b.right))),
          top: Math.max(0, free.top),
          bottom: Math.min(chart.h, free.bottom),
        }
      : { left: 0, right: chart.w, top: 0, bottom: chart.h };
    const textIsClear = (s: LabelSpot) =>
      footprint(town, s).text.every(
        (box) =>
          isFree(box) && box.left >= inside.left && box.top >= inside.top && box.right <= inside.right && box.bottom <= inside.bottom,
      );
    const spot =
      town.spots
        .map((tier) => tier.find((s) => textIsClear(s) && footprint(town, s).leader.every(isFree)) ?? tier.find(textIsClear))
        .find((found) => found !== undefined) ?? usualSpot;
    placed.push(...allOf(footprint(town, spot)));
    return spot;
  });
}
