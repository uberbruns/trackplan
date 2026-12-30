// Label placement: puts every label beside its track piece, clear of tracks and other labels.
// All values in SVG coordinates (mm, y down).

const DIRECTIONS = 24;
const DISTANCE_STEP = 10;
const MAX_DISTANCE = 360; // between track edge and label
const GAP = 7; // free space around labels and tracks
const PASSES = 8;
const FAR = 90; // labels that cost more than this may push others aside
const ATTEMPTS = 6; // positions tried for that
const MORE_ATTEMPTS = 80; // the same for labels that overlap something
const MAX_PUSHED = 3;

// Costs, in mm of additional distance
const OVERLAPS_LABEL = 4000;
const OVERLAPS_TRACK = 3000;
const LINE_OVER_LABEL = 2500;
const LINES_CROSS = 500;
const LINE_OVER_TRACK = 250;
const OUTSIDE = 1500;

/**
 * Place labels. Labels at the start of the list get the better places.
 *
 * labels: [{ id, x, y, angle, width, height, side }]; x, y is the point on the track, angle the direction of the
 *   track and side the preferred direction (optional, radians)
 * tracks: [{ id, points }], fixed: [{ x, y, width, height }] with x, y at the center
 * area: { x, y, width, height } that should hold all labels
 *
 * Returns per label { x, y, line }: the center and the connecting line [x1, y1, x2, y2] from track to label.
 */
export function placeLabels(labels, tracks, fixed, area, trackWidth) {
  const index = new PointIndex(tracks, trackWidth / 2);
  const all = labels.map((label) => candidates(label, area, trackWidth));
  const obstacleCost = (option, id) =>
    index.countInBox(option.box, GAP) * OVERLAPS_TRACK +
    index.countOnLine(option.line, id) * LINE_OVER_TRACK +
    fixed.filter((f) => boxesOverlap(option.box, f, GAP)).length * OVERLAPS_LABEL +
    fixed.filter((f) => lineHitsBox(option.line, f, 2)).length * LINE_OVER_LABEL;
  const placed = labels.map(() => null);
  const place = (i) => (placed[i] = cheapest(all[i], placed, i, (option) => obstacleCost(option, labels[i].id)));
  for (let pass = 0; pass < PASSES; pass++) {
    let changed = false;
    labels.forEach((_, i) => {
      const before = placed[i];
      changed = place(i) !== before || changed;
    });
    labels.forEach((_, i) => {
      changed = pushAside(i, all[i], placed, place) || changed;
    });
    if (!changed) break;
  }
  return placed.map(({ box, line }) => ({ x: box.x, y: box.y, line }));
}

/** All positions of a label, sorted by cost without any obstacles. */
function candidates(label, area, trackWidth) {
  const result = [];
  for (let i = 0; i < DIRECTIONS; i++) {
    const direction = label.angle + Math.PI / 2 + (i * 2 * Math.PI) / DIRECTIONS;
    const [dx, dy] = [Math.cos(direction), Math.sin(direction)];
    const slant = 1 - Math.abs(Math.sin(direction - label.angle)); // 0 at a right angle to the track
    const wrongSide = label.side == null ? 0 : 1 - Math.cos(direction - label.side);
    const reach = Math.min(label.width / 2 / Math.abs(dx || 1e-9), label.height / 2 / Math.abs(dy || 1e-9));
    for (let distance = trackWidth / 2 + GAP; distance <= MAX_DISTANCE; distance += DISTANCE_STEP) {
      const center = distance + reach;
      const box = { x: label.x + dx * center, y: label.y + dy * center, width: label.width, height: label.height };
      const line = [label.x, label.y, label.x + dx * distance, label.y + dy * distance];
      const cost = distance + slant * 40 + wrongSide * 15 + (isInside(box, area) ? 0 : OUTSIDE);
      result.push({ box, line, cost, bounds: boundsOf(box, line) });
    }
  }
  return result.sort((a, b) => a.cost - b.cost);
}

/** Move a badly placed label closer and find new places for the labels in its way, if that is better in total. */
function pushAside(self, options, placed, place) {
  const current = costOf(self, placed);
  if (current <= FAR) return false;
  let attempts = current < OUTSIDE ? ATTEMPTS : MORE_ATTEMPTS;
  for (const option of options) {
    if (option.cost >= current || !attempts) break;
    if (option.obstacles == null || option.cost + option.obstacles >= current) continue;
    const pushed = placed.flatMap((other, i) => (i !== self && other && pairCost(option, other) ? [i] : []));
    if (!pushed.length || pushed.length > MAX_PUSHED) continue;
    attempts--;
    const involved = [self, ...pushed];
    const before = involved.map((i) => placed[i]);
    const costBefore = totalCost(involved, placed);
    placed[self] = option;
    for (const i of pushed) placed[i] = null;
    for (const i of pushed) place(i);
    if (totalCost(involved, placed) < costBefore - 1) return true;
    involved.forEach((i, k) => (placed[i] = before[k]));
  }
  return false;
}

const costOf = (i, placed) =>
  placed.reduce((sum, other, j) => (j === i ? sum : sum + pairCost(placed[i], other)), placed[i].cost + placed[i].obstacles);

/** Cost of some labels; a conflict between two of them counts once. */
function totalCost(group, placed) {
  let sum = 0;
  group.forEach((i, k) => {
    sum += costOf(i, placed);
    for (const j of group.slice(0, k)) sum -= pairCost(placed[i], placed[j]);
  });
  return sum;
}

/** Area a label and its line take up, with the free space around it. */
function boundsOf(box, [ax, ay, bx, by]) {
  const [w, h] = [box.width / 2 + GAP, box.height / 2 + GAP];
  return {
    left: Math.min(box.x - w, ax, bx),
    right: Math.max(box.x + w, ax, bx),
    top: Math.min(box.y - h, ay, by),
    bottom: Math.max(box.y + h, ay, by),
  };
}

function pairCost(a, b) {
  const [p, q] = [a.bounds, b.bounds];
  if (p.left > q.right || q.left > p.right || p.top > q.bottom || q.top > p.bottom) return 0;
  let cost = 0;
  if (boxesOverlap(a.box, b.box, GAP)) cost += OVERLAPS_LABEL;
  if (lineHitsBox(a.line, b.box, 2)) cost += LINE_OVER_LABEL;
  if (lineHitsBox(b.line, a.box, 2)) cost += LINE_OVER_LABEL;
  if (linesCross(a.line, b.line)) cost += LINES_CROSS;
  return cost;
}

function cheapest(options, placed, self, obstacleCost) {
  let best = null;
  let lowest = Infinity;
  for (const option of options) {
    if (option.cost >= lowest) break;
    option.obstacles ??= obstacleCost(option); // calculated only for positions that are reached
    let cost = option.cost + option.obstacles;
    for (let i = 0; i < placed.length && cost < lowest; i++) {
      if (placed[i] && i !== self) cost += pairCost(option, placed[i]);
    }
    if (cost < lowest) [best, lowest] = [option, cost];
  }
  return best;
}

/** Points along all tracks in a grid, for fast distance checks. */
class PointIndex {
  static CELL = 100;
  static STEP = 10;

  constructor(tracks, radius) {
    this.radius = radius;
    this.cells = new Map();
    for (const { id, points } of tracks)
      for (let i = 1; i < points.length; i++) {
        const [[ax, ay], [bx, by]] = [points[i - 1], points[i]];
        const steps = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / PointIndex.STEP));
        for (let s = 0; s <= steps; s++) this.add(id, ax + ((bx - ax) * s) / steps, ay + ((by - ay) * s) / steps);
      }
  }

  add(id, x, y) {
    const key = `${Math.floor(x / PointIndex.CELL)},${Math.floor(y / PointIndex.CELL)}`;
    if (!this.cells.has(key)) this.cells.set(key, []);
    this.cells.get(key).push({ id, x, y });
  }

  *near(x0, y0, x1, y1) {
    const cell = (v) => Math.floor(v / PointIndex.CELL);
    for (let cx = cell(x0); cx <= cell(x1); cx++)
      for (let cy = cell(y0); cy <= cell(y1); cy++) yield* this.cells.get(`${cx},${cy}`) ?? [];
  }

  /** Number of track pieces that reach into a box. */
  countInBox({ x, y, width, height }, gap) {
    const r = this.radius + gap;
    const [w, h] = [width / 2, height / 2];
    const found = new Set();
    for (const p of this.near(x - w - r, y - h - r, x + w + r, y + h + r))
      if (Math.hypot(Math.max(0, Math.abs(p.x - x) - w), Math.max(0, Math.abs(p.y - y) - h)) < r) found.add(p.id);
    return found.size;
  }

  /** Number of track pieces under a line, without the piece it belongs to. */
  countOnLine([ax, ay, bx, by], own) {
    const r = this.radius * 0.8;
    const found = new Set();
    for (const p of this.near(Math.min(ax, bx) - r, Math.min(ay, by) - r, Math.max(ax, bx) + r, Math.max(ay, by) + r))
      if (p.id !== own && !found.has(p.id) && distanceToLine(p, ax, ay, bx, by) < r && Math.hypot(p.x - ax, p.y - ay) > 2 * this.radius)
        found.add(p.id);
    return found.size;
  }
}

function distanceToLine({ x, y }, ax, ay, bx, by) {
  const [dx, dy] = [bx - ax, by - ay];
  const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x - ax - t * dx, y - ay - t * dy);
}

const boxesOverlap = (a, b, gap) =>
  Math.abs(a.x - b.x) < (a.width + b.width) / 2 + gap && Math.abs(a.y - b.y) < (a.height + b.height) / 2 + gap;

const isInside = (box, area) =>
  box.x - box.width / 2 >= area.x &&
  box.x + box.width / 2 <= area.x + area.width &&
  box.y - box.height / 2 >= area.y &&
  box.y + box.height / 2 <= area.y + area.height;

/** Does a line touch a box? Clips the line at the sides of the box. */
function lineHitsBox([ax, ay, bx, by], box, gap) {
  let [from, to] = [0, 1];
  for (const [a, d, center, half] of [
    [ax, bx - ax, box.x, box.width / 2 + gap],
    [ay, by - ay, box.y, box.height / 2 + gap],
  ]) {
    if (Math.abs(d) < 1e-9) {
      if (Math.abs(a - center) > half) return false;
      continue;
    }
    const [t1, t2] = [(center - half - a) / d, (center + half - a) / d];
    from = Math.max(from, Math.min(t1, t2));
    to = Math.min(to, Math.max(t1, t2));
  }
  return from <= to;
}

function linesCross([ax, ay, bx, by], [cx, cy, dx, dy]) {
  const side = (px, py, qx, qy, rx, ry) => Math.sign((qx - px) * (ry - py) - (qy - py) * (rx - px));
  return side(ax, ay, bx, by, cx, cy) !== side(ax, ay, bx, by, dx, dy) && side(cx, cy, dx, dy, ax, ay) !== side(cx, cy, dx, dy, bx, by);
}
