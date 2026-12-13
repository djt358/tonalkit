// What the chart shows besides the lines: the time window worth drawing, and an arrow for
// advice that has a place on the contour (start, end, turning point). Pure.
import type { Delta, ExplainedSyllable, Explanation } from "../engine/types";
import { chaoToY, type Plot, timeToX } from "./scale";

export const WINDOW_PAD_MS = 120;
/** The shortest arrow drawn, in SVG units, so small advice is still visible. */
export const MIN_ARROW = 14;

export function viewWindow(e: Explanation): { startMs: number; endMs: number } {
  if (e.syllables.length === 0) return { startMs: 0, endMs: e.duration_ms };
  const start = Math.min(...e.syllables.map((s) => s.start_ms));
  const end = Math.max(...e.syllables.map((s) => s.end_ms));
  return { startMs: Math.max(0, start - WINDOW_PAD_MS), endMs: Math.min(e.duration_ms, end + WINDOW_PAD_MS) };
}

export interface Arrow {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

function vertical(x: number, from: number, to: number, up: boolean): Arrow {
  const y2 = up ? Math.min(to, from - MIN_ARROW) : Math.max(to, from + MIN_ARROW);
  return { x1: x, y1: from, x2: x, y2 };
}

export function adviceArrow(d: Delta, s: ExplainedSyllable, plot: Plot): Arrow | null {
  const m = s.measured;
  if (!m || m.length === 0) return null;
  const at = (i: number, values: readonly number[]) => chaoToY(values[Math.min(i, values.length - 1)] as number, plot);
  const xStart = timeToX(s.start_ms, plot);
  const xEnd = timeToX(s.end_ms, plot);
  const last = m.length - 1;
  switch (d.kind) {
    case "StartHigher":
    case "StartLower":
      return vertical(xStart, at(0, m), at(0, s.target), d.kind === "StartHigher");
    case "EndHigher":
    case "EndLower":
      return vertical(xEnd, at(last, m), at(s.target.length - 1, s.target), d.kind === "EndHigher");
    case "TurnEarlier":
    case "TurnLater": {
      let turn = 0;
      for (let i = 1; i < m.length; i++) if ((m[i] as number) < (m[turn] as number)) turn = i;
      const x = timeToX(s.start_ms + (turn / Math.max(1, last)) * (s.end_ms - s.start_ms), plot);
      const y = at(turn, m);
      return { x1: x, y1: y, x2: d.kind === "TurnEarlier" ? x - MIN_ARROW : x + MIN_ARROW, y2: y };
    }
    default:
      return null;
  }
}
