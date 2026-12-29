// View only: receives the computed plan via SSE and draws it as SVG.

import { placeLabels } from "./labels.js";
import { renderSheet } from "./sheet.js";
import { svgEl } from "./svg.js";

const $ = (id) => document.getElementById(id);
const svg = $("plan");
const MODULE_COLORS = ["#2f7fc1", "#d99a00", "#1c9950", "#d6247f", "#7d5ba6", "#c4562a", "#168c8c", "#7a7f33"];
const TRACK_TYPES = {
  straight: ["Straight", "#2f7fc1"],
  curve: ["Curve", "#d99a00"],
  turnout: ["Turnout", "#1c9950"],
  curved_turnout: ["Curved turnout", "#7d5ba6"],
  three_way_turnout: ["Three-way turnout", "#168c8c"],
  double_slip: ["Double slip", "#d6247f"],
  crossing: ["Crossing", "#7a7f33"],
  special: ["Special function", "#c4562a"], // e.g. feeder or uncoupler track
  bumper: ["Buffer stop", "#8b9199"],
};
const FONT_SIZES = { article: 30, name: 32, note: 30 }; // mm

let received = null; // plan as sent by the server
let plan = null; // the same as drawn, turned if selected
let layout = new URLSearchParams(location.search).get("layout"); // file shown, relative to the folder
let events = null;
let view = null; // visible area { x, y, width, height } in SVG coordinates
let viewChanged = false; // true once the user has moved the visible area
let selection = null; // ID of a structure node or track piece
let signatures = null;
let placement = { key: null, positions: [] }; // label positions, kept until the drawn tracks change
const hidden = new Set(); // IDs of structure nodes and track pieces hidden in the drawing
// "layout:ID" of folded modules and unfolded tracks; by default modules are open and tracks are folded
const toggled = new Set(JSON.parse(localStorage.getItem("trackplan.toggled") ?? "[]"));

// --- Helpers ----------------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attributes)) e.setAttribute(k, v);
  e.append(...children.filter((c) => c != null));
  return e;
}

const pathData = (points) => "M" + points.map(([x, y]) => `${x.toFixed(2)} ${(-y).toFixed(2)}`).join("L");
const belongsTo = (id, node) => id === node || id.startsWith(node + "/");

const isHidden = (id) => [...hidden].some((node) => belongsTo(id, node));

/** Parallel of a polyline; a positive distance lies to the left. */
function parallel(points, distance) {
  return points.map(([x, y], i) => {
    const [ax, ay] = points[Math.max(0, i - 1)];
    const [bx, by] = points[Math.min(points.length - 1, i + 1)];
    const l = Math.hypot(bx - ax, by - ay) || 1;
    return [x - ((by - ay) / l) * distance, y + ((bx - ax) / l) * distance];
  });
}

/** Point and direction at the middle of a polyline. */
function midpoint(points) {
  const i = Math.floor((points.length - 1) / 2);
  const [a, b] = [points[i], points[i + 1]];
  const even = points.length % 2 === 0;
  return {
    x: even ? (a[0] + b[0]) / 2 : a[0],
    y: even ? (a[1] + b[1]) / 2 : a[1],
    angle: Math.atan2(b[1] - a[1], b[0] - a[0]),
  };
}

/** Center of the board, or of the tracks if the plan has no board. The drawing turns around it. */
function turningPoint({ board, bounds }) {
  const [x0, y0, x1, y1] = board ? [0, 0, ...board] : bounds ?? [0, 0, 0, 0];
  return [(x0 + x1) / 2, (y0 + y1) / 2];
}

/** Copy of a plan turned by 180°. Only the positions change, so all texts stay upright. */
function turnedPlan(original) {
  const [cx, cy] = turningPoint(original);
  const turn = (point) => point && [2 * cx - point[0], 2 * cy - point[1]];
  const turnPoint = (entry) => ({ ...entry, point: turn(entry.point) });
  const { bounds } = original;
  return {
    ...original,
    bounds: bounds && [...turn(bounds.slice(2)), ...turn(bounds.slice(0, 2))],
    pieces: original.pieces.map((p) => ({
      ...p,
      lines: p.lines.map((l) => l.map(turn)),
      ports: Object.fromEntries(Object.entries(p.ports).map(([name, point]) => [name, turn(point)])),
    })),
    openEnds: original.openEnds?.map(turn),
    notes: original.notes?.map(turnPoint),
    messages: original.messages.map(turnPoint),
  };
}

// --- Drawing ----------------------------------------------------------------

const typeOf = (piece) => (piece.function ? "special" : piece.kind);

function colorOf(piece) {
  if (piece.clipOn) return TRACK_TYPES[typeOf(piece)]?.[1];
  if ($("color").value === "type") return TRACK_TYPES[typeOf(piece)]?.[1];
  if ($("color").value === "radius") return plan.system.groups[piece.group]?.color;
  if ($("color").value === "module") {
    const i = plan.structure.findIndex((n) => belongsTo(piece.id, n.id));
    return MODULE_COLORS[i % MODULE_COLORS.length];
  }
  return null;
}

function draw(changed = new Set()) {
  svg.replaceChildren();
  if (!plan?.system) return;
  const { roadbedWidth, gauge } = plan.system;
  if (plan.board) drawBoard(...plan.board);

  const pieces = plan.pieces.filter((p) => !isHidden(p.id)).sort((a, b) => a.level - b.level);
  const visibleEnds = new Set(pieces.flatMap((p) => Object.values(p.ports).map(String)));
  const joints = svgEl("g");
  const labels = svgEl("g");
  for (const piece of pieces) {
    const g = svgEl("g", { class: "piece", "data-id": piece.id });
    if (piece.level > 0) g.classList.add("raised");
    if (changed.has(piece.id)) g.classList.add("changed");
    const color = colorOf(piece);
    if (color) g.style.setProperty("--color", color);
    if (piece.clipOn) {
      // Not a track: a frame on the rails of the piece underneath, which stays visible
      const [left, right] = [1, -1].map((side) => parallel(piece.lines[0], side * (gauge / 2 + 3)));
      const d = pathData([...left, ...right.reverse()]);
      g.append(svgEl("path", { class: "clip-on-edge", d }), svgEl("path", { class: "clip-on", d }));
    } else {
      for (const l of piece.lines) g.append(svgEl("path", { class: "roadbed", d: pathData(l), "stroke-width": roadbedWidth }));
      for (const l of piece.lines) g.append(svgEl("path", { class: "sleepers", d: pathData(l) }));
      for (const l of piece.lines)
        for (const side of [1, -1]) g.append(svgEl("path", { class: "rail", d: pathData(parallel(l, (side * gauge) / 2)) }));
    }
    if (piece.kind === "bumper") {
      const l = piece.lines[0];
      const reach = piece.clipOn ? roadbedWidth / 2 + 6 : 15;
      g.append(svgEl("path", { class: "bumper", d: pathData([parallel(l, reach).at(-1), parallel(l, -reach).at(-1)]) }));
    }
    svg.append(g);
  }

  for (const [x, y] of plan.openEnds.filter((p) => visibleEnds.has(String(p)))) joints.append(svgEl("circle", { class: "open-end", cx: x, cy: -y, r: 9 }));
  for (const piece of pieces) {
    if (piece.clipOn) continue;
    // Joint line across the track at the start of each route
    for (const l of piece.lines) {
      const ends = [parallel(l, roadbedWidth / 2)[0], parallel(l, -roadbedWidth / 2)[0]];
      joints.append(svgEl("path", { class: "joint", d: pathData(ends) }));
    }
  }
  drawLabels(pieces, labels);
  svg.append(joints, labels);
  for (const n of plan.notes) svg.append(svgEl("text", { class: "note", x: n.point[0], y: -n.point[1], "font-size": FONT_SIZES.note }, n.text));
  for (const m of plan.messages) {
    if (m.point && m.severity !== "info")
      svg.append(svgEl("circle", { class: `marker ${m.severity}`, cx: m.point[0], cy: -m.point[1], r: 38 }));
  }
  markSelection();
}

function drawBoard(width, height) {
  svg.append(svgEl("rect", { class: "board", x: 0, y: -height, width, height }));
  // The grid starts at the origin of the layout, which is at the top right of a turned board.
  const fromOrigin = (value, size) => ($("turned").checked ? size - value : value);
  for (let i = 100; i < width; i += 100) {
    const x = fromOrigin(i, width);
    svg.append(svgEl("line", { class: i % 500 ? "grid" : "grid major", x1: x, x2: x, y1: 0, y2: -height }));
  }
  for (let i = 100; i < height; i += 100) {
    const y = -fromOrigin(i, height);
    svg.append(svgEl("line", { class: i % 500 ? "grid" : "grid major", x1: 0, x2: width, y1: y, y2: y }));
  }
  if ($("dimensions").checked) drawDimensions(width, height);
  if ($("directions").checked) drawDirections(width, height);
}

/** Dimension lines below and to the left of the board. */
function drawDimensions(width, height) {
  const [distance, tick] = [32, 10];
  svg.append(
    svgEl("path", {
      class: "dimension",
      d:
        `M0 ${distance}H${width}M0 ${distance - tick}v${2 * tick}M${width} ${distance - tick}v${2 * tick}` +
        `M${-distance} 0V${-height}M${-distance - tick} 0h${2 * tick}M${-distance - tick} ${-height}h${2 * tick}`,
    }),
    svgEl("text", { class: "dimension-text", x: width / 2, y: distance }, `${width} mm`),
    svgEl(
      "text",
      { class: "dimension-text", transform: `translate(${-distance} ${-height / 2}) rotate(-90)` },
      `${height} mm`,
    ),
  );
}

/**
 * Cardinal directions around the board, at the bottom and left beyond the dimension lines. North is at the top
 * of the layout, so it is at the bottom of a turned board.
 */
function drawDirections(width, height) {
  const beyond = $("dimensions").checked ? 78 : 34;
  const [north, east, south, west] = $("turned").checked ? ["S", "W", "N", "E"] : ["N", "E", "S", "W"];
  for (const [text, x, y] of [
    [north, width / 2, -height - 34],
    [east, width + 34, -height / 2],
    [south, width / 2, beyond],
    [west, -beyond, -height / 2],
  ])
    svg.append(svgEl("text", { class: "cardinal", x, y }, text));
}

/** Article numbers and names beside the tracks, each connected to its piece by a line. */
function drawLabels(pieces, target) {
  const { roadbedWidth } = plan.system;
  const names = pieces.filter((p) => p.name).map((p) => label(p, "name", p.name));
  const articles = pieces.map((p) => label(p, "article", p.article));
  const labels = [...names, ...articles];
  // A clip-on buffer stop only takes up the space of its beam.
  const linesOf = (p) => (p.clipOn ? [[8, -8].map((side) => parallel(p.lines[0], side).at(-1))] : p.lines);
  const tracks = pieces.flatMap((p) => linesOf(p).map((l) => ({ id: p.id, points: l.map(([x, y]) => [x, -y]) })));
  const notes = plan.notes.map((n) => ({ x: n.point[0], y: -n.point[1], ...textSize("note", n.text) }));
  const [x0, y0, x1, y1] = plan.board ? [0, 0, ...plan.board] : plan.bounds;
  const area = { x: x0, y: -y1, width: x1 - x0, height: y1 - y0 };
  const key = JSON.stringify([labels, tracks, notes, area]);
  if (placement.key !== key) placement = { key, positions: placeLabels(labels, tracks, notes, area, roadbedWidth) };
  placement.positions.forEach(({ x, y, line }, i) => {
    const { kind, text, clipOn } = labels[i];
    const [ax, ay, bx, by] = line.map((v) => v.toFixed(1));
    const d = `M${ax} ${ay}L${bx} ${by}`;
    const connector = svgEl("path", { class: `connector ${kind}`, d });
    const caption = svgEl("text", { class: `label ${kind}`, x, y, "font-size": FONT_SIZES[kind] }, text);
    const color = colorOf(pieces.find((p) => p.id === labels[i].id));
    if (color) for (const e of [connector, caption]) e.style.setProperty("--color", color);
    target.append(
      ...(clipOn ? [] : [svgEl("path", { class: `connector-edge ${kind}`, d })]), // would cut through the red beam
      connector,
      ...(clipOn ? [] : [svgEl("circle", { class: `connector-end ${kind}`, cx: ax, cy: ay, r: 5 })]),
      caption,
    );
  });
}

function label(piece, kind, text) {
  const main = piece.lines[0];
  const m = midpoint(main);
  if (piece.clipOn) [m.x, m.y] = main.at(-1); // the middle belongs to the label of the track underneath
  const result = { id: piece.id, kind, text, clipOn: piece.clipOn, x: m.x, y: -m.y, angle: -m.angle, ...textSize(kind, text) };
  if (kind === "name") {
    // The name goes on the side away from the diverging branch.
    const branch = piece.lines[1]?.at(-1) ?? main[0];
    const isLeft = (branch[1] - m.y) * Math.cos(m.angle) - (branch[0] - m.x) * Math.sin(m.angle) > 0;
    result.side = -m.angle + (isLeft ? Math.PI / 2 : -Math.PI / 2);
  }
  return result;
}

const textMeasure = document.createElement("canvas").getContext("2d");

function textSize(kind, text) {
  const height = FONT_SIZES[kind];
  textMeasure.font = kind === "article" ? `500 ${height}px ui-monospace, monospace` : `750 ${height}px system-ui, sans-serif`;
  return { width: textMeasure.measureText(text).width, height };
}

function markSelection() {
  for (const g of svg.querySelectorAll(".piece"))
    g.classList.toggle("selected", selection != null && belongsTo(g.dataset.id, selection));
  for (const b of $("structure").querySelectorAll(".node")) b.setAttribute("aria-pressed", b.dataset.id === selection);
}

function applyOptions() {
  svg.classList.toggle("hide-articles", !$("articles").checked);
  svg.classList.toggle("hide-names", !$("names").checked);
  svg.classList.toggle("hide-joints", !$("joints").checked);
  svg.classList.toggle("tinted", $("color").value !== "ballast");
}

/** Names and colors for the current coloring: [[name, color]]. */
function legendEntries() {
  const mode = $("color").value;
  if (mode === "type") {
    const used = new Set(plan.pieces.map(typeOf));
    return Object.entries(TRACK_TYPES).filter(([k]) => used.has(k)).map(([, entry]) => entry);
  }
  if (mode === "radius" && plan.system) {
    const used = new Set(plan.pieces.map((p) => p.group));
    return Object.entries(plan.system.groups).filter(([k]) => used.has(k)).map(([, g]) => [g.name, g.color]);
  }
  if (mode === "module") return plan.structure.map((n, i) => [n.name, MODULE_COLORS[i % MODULE_COLORS.length]]);
  return [];
}

function showLegend() {
  const entries = legendEntries();
  $("show-legend").disabled = !entries.length;
  $("legend").hidden = !entries.length || !$("show-legend").checked;
  $("legend").replaceChildren(
    ...entries.map(([name, color]) => {
      const swatch = el("i");
      swatch.style.background = color;
      return el("div", {}, swatch, name);
    }),
  );
}

/** There is nothing to save without a drawing, and an outdated one should not be printed. */
function updateSave() {
  $("save").disabled = !plan || plan.syntaxError || !plan.pieces.length;
}

/** Save the whole layout with the current settings as an image for printing. */
async function save() {
  $("save").disabled = true;
  try {
    const title = plan.title ?? plan.file;
    const sheet = await renderSheet({
      drawing: svg,
      title,
      description: plan.description ?? "",
      note: $("board-size").textContent,
      legend: $("show-legend").checked ? legendEntries() : [],
    });
    const url = URL.createObjectURL(sheet);
    el("a", { href: url, download: `${title}.jpg` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000); // the download may start later
  } finally {
    updateSave();
  }
}

// --- Sidebar ----------------------------------------------------------------

function showLists() {
  document.title = plan.title ?? plan.file;
  $("title").textContent = plan.title ?? plan.file;
  $("description").textContent = plan.description ?? "";
  updateSave();
  for (const id of ["dimensions", "directions"]) $(id).disabled = !plan.board;
  $("board-size").textContent = plan.board ? `Board ${plan.board.join(" × ")} mm` : "Board size not set";

  const severities = { error: "Error", warning: "Warning", info: "Info" };
  $("messages-count").textContent = plan.messages.filter((m) => m.severity !== "info").length || "";
  const rows = plan.messages.map((m, i) => {
    const b = el("button", { type: "button", class: m.severity }, el("b", {}, severities[m.severity]), ` ${m.text}`);
    if (m.source) b.append(el("span", { class: "source" }, m.source));
    if (m.point) b.onclick = () => showArea([plan.messages[i].point], 300);
    return el("li", {}, b);
  });
  if (plan.syntaxError && plan.pieces.length)
    rows.unshift(el("li", { class: "empty" }, "The drawing shows the last valid state."));
  $("messages").replaceChildren(...(rows.length ? rows : [el("li", { class: "empty" }, "None. The plan is valid.")]));

  const piecesByTrack = Map.groupBy(plan.pieces, (p) => p.id.slice(0, p.id.lastIndexOf("/")));
  $("structure").replaceChildren(...plan.structure.map((n) => structureEntry(n, piecesByTrack)));
  updateVisibility();
  const parts = plan.partsList ?? [];
  $("inventory").hidden = !plan.inventory;
  $("inventory").textContent = `Needed / available in ${plan.inventory}`;
  $("size").textContent = plan.size ? `${plan.size.map((v) => (v / 1000).toFixed(2)).join(" × ")} m` : "";
  $("parts-count").textContent = parts.reduce((n, p) => n + p.count, 0) || "";
  $("parts").tBodies[0].replaceChildren(
    ...parts.map((p) => {
      const known = p.available != null;
      const count = known ? `${p.count} / ${p.available}` : `${p.count} ×`;
      const row = el("tr", {}, el("td", {}, count), el("td", {}, p.article), el("td", {}, p.name));
      row.classList.toggle("lacking", known && p.available < p.count);
      return row;
    }),
  );
  const stock = plan.remainingStock ?? [];
  $("stock-count").textContent = stock.reduce((n, p) => n + p.count, 0) || "";
  $("stock-source").textContent = !plan.remainingStock
    ? "No inventory for this layout."
    : stock.length
      ? `Not used from ${plan.inventory}`
      : `Everything from ${plan.inventory} is used.`;
  $("stock").tBodies[0].replaceChildren(
    ...stock.map((p) => el("tr", {}, el("td", {}, `${p.count} ×`), el("td", {}, p.article), el("td", {}, p.name))),
  );
}

/** Module or track with its contents. The track pieces are the leaves. */
function structureEntry(node, piecesByTrack) {
  const detail = node.kind === "module" ? node.module : `${(node.length / 1000).toFixed(2)} m`;
  const b = el(
    "button",
    { type: "button", class: "node", "data-id": node.id, "aria-pressed": "false" },
    el("span", { class: "row" }, el("b", {}, node.name), el("span", {}, detail)),
    node.doc ? el("span", { class: "doc" }, node.doc) : null,
    el("span", { class: "source" }, node.source),
  );
  b.onclick = () => select(node.id, true);
  const entries = [
    ...node.children.map((n) => structureEntry(n, piecesByTrack)),
    ...(piecesByTrack.get(node.id) ?? []).map(pieceEntry),
  ];
  const children = entries.length ? el("ul", {}, ...entries) : null;
  return el("li", {}, el("div", { class: "entry" }, foldButton(node, children), b, visibilityButton(node)), children);
}

function pieceEntry(piece) {
  const b = el(
    "button",
    { type: "button", class: "node", "data-id": piece.id, "aria-pressed": "false", title: piece.source },
    el("span", { class: "row" }, el("b", {}, piece.article), el("span", {}, piece.name ?? "")),
    el("span", { class: "doc" }, piece.doc ? `${piece.label}\n${piece.doc}` : piece.label),
  );
  b.onclick = () => select(piece.id, true);
  const name = piece.name ?? piece.article;
  return el("li", { class: "piece-entry" }, el("div", { class: "entry" }, b, visibilityButton({ id: piece.id, name })));
}

function foldButton(node, children) {
  const b = el("button", { type: "button", class: "fold", "aria-label": `Contents of ${node.name}` });
  b.disabled = !children;
  if (!children) return b;
  const key = `${layout}:${node.id}`;
  const update = () => {
    children.hidden = toggled.has(key) === (node.kind === "module");
    b.setAttribute("aria-expanded", !children.hidden);
  };
  b.onclick = () => {
    toggle(toggled, key);
    localStorage.setItem("trackplan.toggled", JSON.stringify([...toggled]));
    update();
  };
  update();
  return b;
}

function visibilityButton(node) {
  const icon = svgEl("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" });
  icon.append(
    svgEl("path", { d: "M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8z" }),
    svgEl("circle", { cx: 8, cy: 8, r: 2 }),
    svgEl("path", { class: "slash", d: "M2.5 13.5l11-11" }),
  );
  const b = el("button", { type: "button", class: "visibility", "data-id": node.id }, icon);
  b.setAttribute("aria-label", `Hide ${node.name}`);
  b.onclick = () => {
    toggle(hidden, node.id);
    updateVisibility();
    draw();
  };
  return b;
}

function toggle(set, value) {
  if (!set.delete(value)) set.add(value);
}

/** Show in the list which nodes are hidden, directly or through a parent. */
function updateVisibility() {
  const buttons = [...$("structure").querySelectorAll(".visibility")];
  for (const b of buttons) {
    const { id } = b.dataset;
    b.setAttribute("aria-pressed", hidden.has(id));
    b.disabled = isHidden(id) && !hidden.has(id);
    b.title = b.disabled ? "Hidden by its module or track" : hidden.has(id) ? "Show in drawing" : "Hide in drawing";
    b.parentElement.classList.toggle("invisible", isHidden(id));
  }
  $("show-all").disabled = !buttons.some((b) => hidden.has(b.dataset.id));
}

function select(id, zoomTo) {
  selection = selection === id ? null : id;
  markSelection();
  if (zoomTo && selection) {
    const points = plan.pieces.filter((p) => belongsTo(p.id, id)).flatMap((p) => p.lines.flat());
    if (points.length) showArea(points, 120);
  }
}

// --- Visible area -----------------------------------------------------------

function setView(next) {
  view = next;
  svg.setAttribute("viewBox", `${next.x} ${next.y} ${next.width} ${next.height}`);
  const pxPerMm = svg.clientWidth / next.width;
  const step = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000].find((v) => v * pxPerMm >= 60) ?? 10000;
  $("scale").firstElementChild.style.width = `${step * pxPerMm}px`;
  $("scale").lastElementChild.textContent = step >= 1000 ? `${step / 1000} m` : `${step / 10} cm`;
}

/** Frame all points with a margin (mm) in the aspect ratio of the stage. */
function frame(points, margin) {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => -p[1]);
  const [x0, x1] = [Math.min(...xs) - margin, Math.max(...xs) + margin];
  const [y0, y1] = [Math.min(...ys) - margin, Math.max(...ys) + margin];
  const ratio = svg.clientWidth / svg.clientHeight || 1;
  const width = Math.max(x1 - x0, (y1 - y0) * ratio);
  const height = width / ratio;
  setView({ x: (x0 + x1 - width) / 2, y: (y0 + y1 - height) / 2, width, height });
}

function setViewChanged(changed) {
  viewChanged = changed;
  $("fit").disabled = !changed;
}

function showArea(points, margin) {
  setViewChanged(true);
  frame(points, margin);
}

function fit() {
  setViewChanged(false);
  const [x0, y0, x1, y1] = plan?.bounds ?? [0, 0, 1000, 600];
  // Around a board there is only room for what is drawn there.
  const margin = plan?.board ? 30 + ($("dimensions").checked ? 40 : 0) + ($("directions").checked ? 50 : 0) : 70;
  frame([[x0, y0], [x1, y1]], margin);
}

function zoom(factor, px, py) {
  const width = Math.min(50000, Math.max(80, view.width * factor));
  const f = width / view.width;
  const box = svg.getBoundingClientRect();
  const x = view.x + ((px - box.left) / box.width) * view.width;
  const y = view.y + ((py - box.top) / box.height) * view.height;
  setViewChanged(true);
  setView({ x: x - (x - view.x) * f, y: y - (y - view.y) * f, width, height: view.height * f });
}

const pointers = new Map();
let moved = false;

svg.addEventListener("wheel", (e) => {
  e.preventDefault();
  const delta = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
  zoom(Math.exp(Math.max(-120, Math.min(120, delta)) * (e.ctrlKey ? 0.01 : 0.002)), e.clientX, e.clientY);
}, { passive: false });

svg.addEventListener("pointerdown", (e) => {
  if (!pointers.size) moved = false;
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
});

window.addEventListener("pointermove", (e) => {
  const previous = pointers.get(e.pointerId);
  if (!previous) return;
  const current = [e.clientX, e.clientY];
  if (!moved && Math.hypot(current[0] - previous[0], current[1] - previous[1]) < 4) return;
  moved = true;
  svg.classList.add("dragging");
  $("tooltip").hidden = true;
  const other = [...pointers].find(([id]) => id !== e.pointerId)?.[1];
  pointers.set(e.pointerId, current);
  if (other) {
    const distance = (p) => Math.hypot(p[0] - other[0], p[1] - other[1]) || 1;
    zoom(distance(previous) / distance(current), other[0], other[1]);
  } else {
    const mmPerPx = view.width / svg.clientWidth;
    setViewChanged(true);
    setView({
      ...view,
      x: view.x - (current[0] - previous[0]) * mmPerPx,
      y: view.y - (current[1] - previous[1]) * mmPerPx,
    });
  }
});

for (const type of ["pointerup", "pointercancel"])
  window.addEventListener(type, (e) => {
    pointers.delete(e.pointerId);
    if (!pointers.size) svg.classList.remove("dragging");
  });

svg.addEventListener("click", (e) => {
  if (moved) return;
  const id = e.target.closest(".piece")?.dataset.id;
  if (id) select(id, false);
  else if (selection) select(selection, false);
});

// --- Tooltip ----------------------------------------------------------------

svg.addEventListener("mousemove", (e) => {
  const tooltip = $("tooltip");
  const id = e.target.closest(".piece")?.dataset.id;
  const piece = id && !pointers.size && plan.pieces.find((p) => p.id === id);
  tooltip.hidden = !piece;
  if (!piece) return;
  tooltip.replaceChildren(
    el("b", {}, `${piece.article} ${piece.label}`),
    el("span", {}, piece.id.replaceAll("/", " / ")),
  );
  if (piece.level) tooltip.append(el("span", {}, `Level ${piece.level}`));
  if (piece.doc) tooltip.append(el("span", { class: "doc" }, piece.doc));
  tooltip.append(el("span", { class: "source" }, piece.source));
  const box = $("stage").getBoundingClientRect();
  tooltip.style.left = `${Math.min(e.clientX - box.left + 14, box.width - tooltip.offsetWidth - 8)}px`;
  tooltip.style.top = `${Math.min(e.clientY - box.top + 14, box.height - tooltip.offsetHeight - 8)}px`;
});
svg.addEventListener("mouseleave", () => ($("tooltip").hidden = true));

// --- Live connection --------------------------------------------------------

function receive(data) {
  const first = !plan;
  received = data;
  received.structure ??= [];
  orient();
  const next = new Map(received.pieces.map((p) => [p.id, JSON.stringify([p.article, p.lines])]));
  const changed = new Set(signatures ? [...next].filter(([id, s]) => signatures.get(id) !== s).map(([id]) => id) : []);
  signatures = next;

  showLists();
  showLegend();
  draw(changed);
  svg.classList.toggle("stale", plan.syntaxError);
  $("tooltip").hidden = true;
  if (first || !viewChanged) fit();
}

/** Show the received plan as it is or turned. */
function orient() {
  plan = $("turned").checked ? turnedPlan(received) : received;
}

/** Turn the drawing and keep the visible part of the layout in view. */
function turnView() {
  orient();
  draw();
  if (!viewChanged) return fit();
  const [cx, cy] = turningPoint(received);
  setView({ ...view, x: 2 * cx - view.x - view.width, y: -2 * cy - view.y - view.height });
}

/** Fill the layout menu. It is disabled if there is no choice. */
function showLayouts({ current, layouts }) {
  layout = current;
  const entries = Object.entries(layouts);
  if (!(current in layouts)) entries.push([current, "Missing"]);
  $("layout").replaceChildren(...entries.map(([file, title]) => el("option", { value: file }, `${title} (${file})`)));
  $("layout").value = current;
  $("layout").disabled = entries.length < 2;
}

function switchLayout(file) {
  layout = file;
  history.replaceState(null, "", `?${new URLSearchParams({ layout })}`);
  received = plan = signatures = selection = null;
  hidden.clear();
  connect();
}
$("layout").addEventListener("change", (e) => switchLayout(e.target.value));

function connect() {
  events?.close();
  events = new EventSource(`/api/live${layout ? `?${new URLSearchParams({ layout })}` : ""}`);
  events.addEventListener("layouts", (e) => showLayouts(JSON.parse(e.data)));
  events.onmessage = (e) => {
    receive(JSON.parse(e.data));
    $("live").className = "";
    $("live").textContent = `Updated ${new Date().toLocaleTimeString("en-GB")}`;
  };
  events.onerror = () => {
    $("live").className = "disconnected";
    $("live").textContent = "Disconnected";
  };
}

for (const id of ["color", "show-legend", "articles", "names", "joints", "dimensions", "directions", "turned"]) {
  const input = $(id);
  const property = input.type === "checkbox" ? "checked" : "value";
  const stored = localStorage.getItem(`trackplan.${id}`);
  if (stored != null) input[property] = property === "checked" ? stored === "true" : stored;
  input.addEventListener("change", () => {
    localStorage.setItem(`trackplan.${id}`, input[property]);
    applyOptions();
    if (!plan) return;
    if (id === "color" || id === "show-legend") showLegend();
    if (id === "color") draw();
    if (id === "turned") turnView();
    if (id === "dimensions" || id === "directions") {
      draw();
      if (!viewChanged) fit();
    }
  });
}
$("fit").onclick = fit;
$("save").onclick = save;
$("show-all").onclick = () => {
  hidden.clear();
  updateVisibility();
  draw();
};

/** The menu opens below its button and stays inside the window. */
$("view-options").addEventListener("toggle", (e) => {
  if (e.newState !== "open") return;
  const menu = e.target;
  const button = $("view-toggle").getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(button.left, innerWidth - menu.offsetWidth - 8))}px`;
  menu.style.top = `${button.bottom + 4}px`;
  menu.style.maxHeight = `${innerHeight - button.bottom - 12}px`;
});
addEventListener("resize", () => $("view-options").hidePopover());

function setSidebar(visible) {
  $("sidebar").hidden = !visible;
  $("sidebar").parentElement.classList.toggle("sidebar-hidden", !visible);
  $("sidebar-toggle").setAttribute("aria-expanded", visible);
  localStorage.setItem("trackplan.sidebar", visible);
}
$("sidebar-toggle").onclick = () => setSidebar($("sidebar").hidden);
setSidebar(localStorage.getItem("trackplan.sidebar") !== "false");
new ResizeObserver(() => {
  if (!view) return;
  if (!viewChanged) return fit();
  setView({ ...view, height: (view.width * svg.clientHeight) / svg.clientWidth });
}).observe(svg);

applyOptions();
connect();
