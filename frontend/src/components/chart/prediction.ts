/**
 * Prediction model. A prediction is a list of vertices on the future 5-minute slot grid:
 * `slot` indexes the server-provided `future_slots` array and `price` is in chart price
 * units. Vertices are therefore stored in (timestamp, price) space — never pixels — and
 * stay aligned however the chart is zoomed, scrolled or resized.
 */
export type PredPoint = { slot: number; price: number };

export function sortPoints(points: PredPoint[]): PredPoint[] {
  return [...points].sort((a, b) => a.slot - b.slot);
}

/** Replace every vertex in [from, to] with linearly interpolated dense vertices. */
export function writeSegment(points: PredPoint[], s0: number, p0: number, s1: number, p1: number): PredPoint[] {
  const lo = Math.min(s0, s1), hi = Math.max(s0, s1);
  const kept = points.filter((p) => p.slot < lo || p.slot > hi);
  const out: PredPoint[] = [];
  for (let s = lo; s <= hi; s++) {
    const t = s1 === s0 ? 1 : (s - s0) / (s1 - s0);
    out.push({ slot: s, price: p0 + (p1 - p0) * t });
  }
  return sortPoints([...kept, ...out]);
}

/** Ramer–Douglas–Peucker simplification in screen space (epsilon in px). */
export function simplify(
  points: PredPoint[],
  toXY: (p: PredPoint) => [number, number] | null,
  epsilon: number,
  range?: [number, number],
): PredPoint[] {
  const inRange = (p: PredPoint) => !range || (p.slot >= range[0] && p.slot <= range[1]);
  const target = points.filter(inRange);
  if (target.length <= 2) return points;
  const xy = target.map(toXY);
  if (xy.some((v) => v === null)) return points;
  const keep = new Array(target.length).fill(false);
  keep[0] = keep[target.length - 1] = true;
  const stack: [number, number][] = [[0, target.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    const [ax, ay] = xy[a]!, [bx, by] = xy[b]!;
    let maxD = -1, idx = -1;
    const dx = bx - ax, dy = by - ay;
    const len = Math.hypot(dx, dy) || 1;
    for (let i = a + 1; i < b; i++) {
      const [px, py] = xy[i]!;
      const d = Math.abs(dy * px - dx * py + bx * ay - by * ax) / len;
      if (d > maxD) { maxD = d; idx = i; }
    }
    if (maxD > epsilon && idx > 0) {
      keep[idx] = true;
      stack.push([a, idx], [idx, b]);
    }
  }
  const simplified = target.filter((_, i) => keep[i]);
  return sortPoints([...points.filter((p) => !inRange(p)), ...simplified]);
}

/** Price of the prediction path at a (fractional) slot, anchored at slot -1. */
export function priceAt(points: PredPoint[], anchor: number, slot: number): number | null {
  if (!points.length) return null;
  const all = [{ slot: -1, price: anchor }, ...points];
  if (slot > all[all.length - 1].slot) return null;
  for (let i = 1; i < all.length; i++) {
    if (slot <= all[i].slot) {
      const a = all[i - 1], b = all[i];
      const t = (slot - a.slot) / (b.slot - a.slot || 1);
      return a.price + (b.price - a.price) * t;
    }
  }
  return null;
}

export function coverage(points: PredPoint[], totalSlots: number): number {
  if (!points.length) return 0;
  return Math.min(1, (points[points.length - 1].slot + 1) / totalSlots);
}
