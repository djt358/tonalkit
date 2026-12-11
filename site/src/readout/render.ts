// Draws the readout: Chao bands 1 to 5 as faint guides, the pitch trace, each syllable's region,
// its target contour as a soft wide ghost and the measured contour as a firm line ending in a
// dot, with an arrow where the advice has a place on the contour. Shape, not only colour, tells
// them apart: ghost is wide and pale, measured is thin and solid, pitch is a fine grey line.
import type { Card } from "../demo/cards";
import { glyphShape } from "../demo/cards";
import { COPY } from "../demo/copy";
import type { ExplainedSyllable, Explanation } from "../engine/types";
import { shownDeltas } from "./advice";
import { adviceArrow, viewWindow } from "./annotate";
import { chaoToY, contourPoints, makePlot, type Plot, pitchPath, resampleContour, smoothPath, timeToX } from "./scale";
import { html, svg } from "./svg";

/** The chart is drawn at its on-screen width, so text and strokes keep their size on phones. */
export const MAX_WIDTH = 640;
export const MIN_WIDTH = 280;

interface Frame {
  width: number;
  height: number;
  plot: Omit<Plot, "durationMs">;
  labelY: number;
}

export function frame(width: number): Frame {
  const w = Math.round(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, width)));
  const height = w < 480 ? 230 : 260;
  return { width: w, height, plot: { left: 40, right: w - 12, top: 14, bottom: height - 40 }, labelY: height - 14 };
}

export interface Readout {
  trace: SVGPathElement | null;
  syllables: {
    region: SVGRectElement;
    label: SVGTextElement;
    ghost: SVGPathElement;
    measured: SVGPathElement | null;
    dot: SVGCircleElement | null;
    arrows: SVGLineElement[];
    /** Where in the trace's drawing (0..1) this syllable starts. */
    at: number;
  }[];
}

function defs(root: SVGSVGElement): void {
  const d = svg("defs", {}, root);
  const hatch = svg(
    "pattern",
    { id: "hatch", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
    d,
  );
  svg("line", { x1: 0, y1: 0, x2: 0, y2: 6, class: "hatch-line" }, hatch);
  const marker = svg(
    "marker",
    {
      id: "arrowhead",
      viewBox: "0 0 10 10",
      refX: 7,
      refY: 5,
      markerWidth: 5,
      markerHeight: 5,
      orient: "auto-start-reverse",
    },
    d,
  );
  svg("path", { d: "M1 1L9 5L1 9", class: "arrowhead" }, marker);
}

function grid(root: SVGSVGElement, plot: Plot): void {
  const g = svg("g", { class: "grid", "aria-hidden": "true" }, root);
  for (let c = 1; c <= 5; c++) {
    const y = chaoToY(c, plot);
    svg("line", { x1: plot.left, x2: plot.right, y1: y, y2: y, class: "band" }, g);
    svg("text", { x: plot.left - 12, y: y + 4, class: "band-label", "text-anchor": "end" }, g).textContent = String(c);
  }
  const high = svg(
    "text",
    { x: plot.left - 12, y: chaoToY(5.45, plot) - 2, class: "band-word", "text-anchor": "end" },
    g,
  );
  high.textContent = COPY.scaleHigh;
  const low = svg(
    "text",
    { x: plot.left - 12, y: chaoToY(0.5, plot) + 12, class: "band-word", "text-anchor": "end" },
    g,
  );
  low.textContent = COPY.scaleLow;
}

function clear(root: SVGSVGElement, f: Frame): void {
  root.replaceChildren();
  root.setAttribute("viewBox", `0 0 ${f.width} ${f.height}`);
  root.setAttribute("width", String(f.width));
  root.setAttribute("height", String(f.height));
  defs(root);
}

interface Layers {
  regions: SVGGElement;
  ghosts: SVGGElement;
  measured: SVGGElement;
}

function layers(root: SVGSVGElement): Layers & { trace: SVGGElement } {
  const regions = svg("g", { class: "layer-regions", "aria-hidden": "true" }, root);
  const trace = svg("g", { class: "layer-trace", "aria-hidden": "true" }, root);
  const ghosts = svg("g", { class: "layer-ghosts", "aria-hidden": "true" }, root);
  const measured = svg("g", { class: "layer-measured", "aria-hidden": "true" }, root);
  return { regions, trace, ghosts, measured };
}

function syllableLayer(
  root: Layers,
  s: ExplainedSyllable,
  text: string,
  plot: Plot,
  at: number,
  labelY: number,
): Readout["syllables"][number] {
  const nm = s.status === "not_measured" || !s.measured;
  const cls = `syllable${nm ? " not-measured" : ""}`;
  const g = svg("g", { class: cls }, root.regions);
  const gGhost = svg("g", { class: cls }, root.ghosts);
  const gMeasured = svg("g", { class: cls }, root.measured);
  const x0 = timeToX(s.start_ms, plot);
  const x1 = timeToX(s.end_ms, plot);
  const region = svg(
    "rect",
    { x: x0, y: plot.top, width: Math.max(1, x1 - x0), height: plot.bottom - plot.top, rx: 6, class: "region" },
    g,
  );
  const ghost = svg(
    "path",
    { d: smoothPath(contourPoints(s.target, s.start_ms, s.end_ms, plot)), class: "ghost" },
    gGhost,
  );
  let measured: SVGPathElement | null = null;
  let dot: SVGCircleElement | null = null;
  const arrows: SVGLineElement[] = [];
  if (!nm && s.measured) {
    const pts = contourPoints(s.measured, s.start_ms, s.end_ms, plot);
    measured = svg("path", { d: smoothPath(pts), class: "measured", pathLength: 1 }, gMeasured);
    const end = pts[pts.length - 1];
    if (end) dot = svg("circle", { cx: end[0], cy: end[1], r: 4, class: "measured-dot" }, gMeasured);
    for (const d of s.deltas) {
      const a = adviceArrow(d, s, plot);
      if (a) arrows.push(svg("line", { ...a, class: "advice-arrow", "marker-end": "url(#arrowhead)" }, gMeasured));
    }
  } else {
    const mid = (x0 + x1) / 2;
    svg("text", { x: mid, y: chaoToY(3, plot) + 4, "text-anchor": "middle", class: "nm-mark" }, g).textContent = "?";
  }
  const label = svg("text", { x: (x0 + x1) / 2, y: labelY, "text-anchor": "middle", class: "syllable-label" }, g);
  label.textContent = text;
  return { region, label, ghost, measured, dot, arrows, at };
}

/** The result: the measured utterance against the card's targets. */
export function renderResult(root: SVGSVGElement, e: Explanation, card: Card, width: number): Readout {
  const f = frame(width);
  clear(root, f);
  const win = viewWindow(e);
  const plot = makePlot({ ...f.plot, durationMs: win.endMs - win.startMs });
  const shift = (ms: number) => ms - win.startMs;
  grid(root, plot);
  const layer = layers(root);
  const frames = e.pitch
    .filter((f) => f.t_ms >= win.startMs && f.t_ms <= win.endMs)
    .map((f) => ({ ...f, t_ms: shift(f.t_ms) }));
  const syllables = e.syllables.map((s, i) => {
    // Only the advice the chip shows gets an arrow.
    const deltas = shownDeltas(s.deltas, e.syllables.length);
    const shifted = { ...s, start_ms: shift(s.start_ms), end_ms: shift(s.end_ms), deltas };
    const at = plot.durationMs > 0 ? shifted.start_ms / plot.durationMs : 0;
    return syllableLayer(layer, shifted, card.syllables[i]?.pinyin ?? s.label ?? "", plot, at, f.labelY);
  });
  const d = pitchPath(frames, plot);
  const trace = d ? svg("path", { d, class: "trace", pathLength: 1 }, layer.trace) : null;
  return { trace, syllables };
}

/** Before recording: the card's target shapes, evenly spaced, so the aim is visible. */
export function renderPreview(root: SVGSVGElement, card: Card, width: number): void {
  const f = frame(width);
  clear(root, f);
  const n = card.syllables.length;
  const slot = 1000 / n;
  const plot = makePlot({ ...f.plot, durationMs: 1000 });
  grid(root, plot);
  card.syllables.forEach((s, i) => {
    const target = resampleContour(glyphShape(s.tone, i === n - 1), 10);
    const syl: ExplainedSyllable = {
      label: s.label,
      expected: s.tone,
      heard: null,
      p_correct: null,
      start_ms: i * slot + slot * 0.18,
      end_ms: (i + 1) * slot - slot * 0.18,
      measured: null,
      target,
      deltas: [],
      status: "measured",
    };
    const g = svg("g", { class: "syllable preview", "aria-hidden": "true" }, root);
    const x0 = timeToX(syl.start_ms, plot);
    const x1 = timeToX(syl.end_ms, plot);
    svg("path", { d: smoothPath(contourPoints(target, syl.start_ms, syl.end_ms, plot)), class: "ghost" }, g);
    svg("text", { x: (x0 + x1) / 2, y: f.labelY, "text-anchor": "middle", class: "syllable-label" }, g).textContent =
      s.pinyin;
  });
}

/** A card's small target glyph: the contour drawn on two faint guides, ending in a dot. */
export function glyph(tone: string, final: boolean, label: string): SVGSVGElement {
  const root = svg("svg", { viewBox: "0 0 48 32", class: "glyph", role: "img", "aria-label": label });
  const plot = makePlot({ left: 6, right: 42, top: 2, bottom: 30, durationMs: 1 });
  svg("line", { x1: 2, x2: 46, y1: chaoToY(5, plot), y2: chaoToY(5, plot), class: "glyph-guide" }, root);
  svg("line", { x1: 2, x2: 46, y1: chaoToY(1, plot), y2: chaoToY(1, plot), class: "glyph-guide" }, root);
  const pts = contourPoints(resampleContour(glyphShape(tone, final), 10), 0, 1, plot);
  svg("path", { d: smoothPath(pts), class: "glyph-line", pathLength: 1 }, root);
  const end = pts[pts.length - 1];
  if (end) svg("circle", { cx: end[0], cy: end[1], r: 2.6, class: "glyph-dot" }, root);
  return root;
}

export { html };
