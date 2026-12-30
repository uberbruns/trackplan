// Saved sheet: the whole drawing with title and legend around it, as a JPEG in print resolution.
// All values in 1/10 mm on paper, unless noted otherwise. In whole mm the font sizes would be so small
// that system fonts widen their letter spacing.

import { svgEl } from "./svg.js";

const WIDTH = 3000;
const HEIGHT = 2000;
const DPI = 300;
const QUALITY = 0.95;
const MARGIN = 80;
const GAP = 40; // between title, drawing and legend
const TITLE = 70; // font sizes
const TEXT = 40;
const LINE = 60; // line height of description and legend
const SWATCH = { width: 80, height: 30, gap: 20 };
const ENTRY_GAP = 70;
const DRAWING_MARGIN = 10; // around the drawing, in mm of the layout

const pixels = (length) => Math.round((length / 254) * DPI);

/**
 * Draw the sheet.
 *
 * drawing: the SVG element of the view, shown completely whatever its visible area is
 * legend: [[name, color]], empty for a sheet without legend
 *
 * Returns the JPEG as a blob.
 */
export async function renderSheet({ drawing, title, description, note, legend }) {
  const sheet = svgEl("svg", { class: "sheet", viewBox: `0 0 ${WIDTH} ${HEIGHT}`, width: pixels(WIDTH), height: pixels(HEIGHT) });
  const css = [...document.styleSheets].flatMap((s) => [...s.cssRules].map((r) => r.cssText)).join("\n");
  sheet.append(svgEl("style", {}, css), svgEl("rect", { class: "paper", width: WIDTH, height: HEIGHT }));

  const inner = WIDTH - 2 * MARGIN;
  const noteWidth = textWidth(note, TEXT);
  sheet.append(
    line(title, MARGIN, MARGIN + TITLE / 2, TITLE, inner - noteWidth - ENTRY_GAP, "title"),
    line(note, WIDTH - MARGIN - noteWidth, MARGIN + TITLE / 2, TEXT, noteWidth, "muted"),
  );
  let top = MARGIN + TITLE;
  if (description) {
    sheet.append(line(description, MARGIN, top + LINE / 2, TEXT, inner, "muted"));
    top += LINE;
  }

  const rows = legendRows(legend, inner);
  const legendTop = HEIGHT - MARGIN - rows.length * LINE;
  rows.forEach((row, i) => {
    const y = legendTop + (i + 0.5) * LINE;
    for (const { x, name, color } of row)
      sheet.append(
        svgEl("rect", { x: MARGIN + x, y: y - SWATCH.height / 2, width: SWATCH.width, height: SWATCH.height, rx: 8, fill: color }),
        line(name, MARGIN + x + SWATCH.width + SWATCH.gap, y, TEXT, inner - SWATCH.width - SWATCH.gap),
      );
  });

  top += GAP;
  const bottom = rows.length ? legendTop - GAP : HEIGHT - MARGIN;
  sheet.append(wholeDrawing(drawing, { x: MARGIN, y: top, width: inner, height: bottom - top }));
  return toJpeg(sheet);
}

/** Copy of the drawing that shows everything in it, without the marks of the current interaction. */
function wholeDrawing(drawing, area) {
  const box = drawing.getBBox();
  const copy = drawing.cloneNode(true);
  copy.removeAttribute("id");
  copy.classList.remove("dragging", "stale");
  for (const piece of copy.querySelectorAll(".piece")) piece.classList.remove("selected", "changed");
  const m = DRAWING_MARGIN;
  copy.setAttribute("viewBox", `${box.x - m} ${box.y - m} ${box.width + 2 * m} ${box.height + 2 * m}`);
  for (const [k, v] of Object.entries(area)) copy.setAttribute(k, v);
  return copy;
}

/** Legend entries side by side, in as many rows as needed. */
function legendRows(legend, width) {
  const rows = [];
  let x = Infinity;
  for (const [name, color] of legend) {
    const needed = SWATCH.width + SWATCH.gap + textWidth(name, TEXT);
    if (x + needed > width) {
      rows.push([]);
      x = 0;
    }
    rows.at(-1).push({ x, name, color });
    x += needed + ENTRY_GAP;
  }
  return rows;
}

/** Text starting at x, set smaller if it is wider than the space. */
function line(text, x, y, size, space, style = "") {
  const width = textWidth(text, size, style === "title");
  return svgEl("text", { class: `line ${style}`, x, y, "font-size": size * Math.min(1, space / (width || 1)) }, text);
}

const measure = document.createElement("canvas").getContext("2d");

function textWidth(text, size, bold = false) {
  measure.font = `${bold ? 650 : 400} ${size}px system-ui, sans-serif`;
  return measure.measureText(text).width;
}

async function toJpeg(sheet) {
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(sheet)], { type: "image/svg+xml" }));
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = pixels(WIDTH);
    canvas.height = pixels(HEIGHT);
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    const jpeg = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
    if (!jpeg) throw new Error("The browser could not create the image");
    return withResolution(await jpeg.arrayBuffer());
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Browsers write JPEGs without a print resolution. Replaces the JFIF header with one that states it. */
function withResolution(buffer) {
  const bytes = new Uint8Array(buffer);
  const hasHeader = bytes[2] === 0xff && bytes[3] === 0xe0;
  const rest = bytes.subarray(hasHeader ? 4 + bytes[4] * 256 + bytes[5] : 2);
  const [high, low] = [DPI >> 8, DPI & 255];
  // SOI, APP0 with 16 bytes: "JFIF", version 1.1, unit dpi, resolution in x and y, no thumbnail
  const header = [0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 1, high, low, high, low, 0, 0];
  return new Blob([new Uint8Array(header), rest], { type: "image/jpeg" });
}
