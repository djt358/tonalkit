// Geometry of the readout: Chao 1 to 5 up the side (scaled to the speaker's register by the
// engine), time across. Pure functions: numbers in, SVG coordinates and path strings out.
import type { PitchFrame } from "../engine/types";

/** Half a band of headroom above 5 and below 1 so overshoot is still visible. */
export const CHAO_MIN = 0.5;
export const CHAO_MAX = 5.5;

export type Point = [number, number];

export interface Plot {
  left: number;
  right: number;
  top: number;
  bottom: number;
  durationMs: number;
}

export function makePlot(p: Plot): Plot {
  return { ...p };
}

function finite(n: number, what: string): number {
  if (!Number.isFinite(n)) throw new RangeError(`${what} is not finite: ${n}`);
  return n;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export function chaoToY(chao: number, plot: Plot): number {
  const c = clamp(finite(chao, "chao"), CHAO_MIN, CHAO_MAX);
  return plot.bottom - ((c - CHAO_MIN) / (CHAO_MAX - CHAO_MIN)) * (plot.bottom - plot.top);
}

export function timeToX(ms: number, plot: Plot): number {
  finite(ms, "time");
  if (plot.durationMs <= 0) return plot.left;
  const t = clamp(ms, 0, plot.durationMs);
  return plot.left + (t / plot.durationMs) * (plot.right - plot.left);
}

/** Voiced runs of the pitch track as points; unvoiced frames split runs, lone frames are dropped. */
export function pitchSegments(frames: readonly PitchFrame[], plot: Plot): Point[][] {
  const segments: Point[][] = [];
  let run: Point[] = [];
  const flush = () => {
    if (run.length >= 2) segments.push(run);
    run = [];
  };
  for (const f of frames) {
    if (f.chao === null) flush();
    else run.push([timeToX(f.t_ms, plot), chaoToY(f.chao, plot)]);
  }
  flush();
  return segments;
}

const fmt = (n: number) => String(Math.round(n * 10) / 10);
const pt = (p: Point) => `${fmt(p[0])} ${fmt(p[1])}`;

/** The pitch trace as one path: straight segments, a fresh move after each gap. */
export function pitchPath(frames: readonly PitchFrame[], plot: Plot): string {
  return pitchSegments(frames, plot)
    .map(
      (seg) =>
        `M${pt(seg[0] as Point)}${seg
          .slice(1)
          .map((p) => `L${pt(p)}`)
          .join("")}`,
    )
    .join("");
}

/** A contour of Chao values spread evenly over [startMs, endMs]. */
export function contourPoints(values: readonly number[], startMs: number, endMs: number, plot: Plot): Point[] {
  if (values.length === 0) return [];
  const vs = values.length === 1 ? [values[0] as number, values[0] as number] : values;
  const x0 = timeToX(startMs, plot);
  const x1 = timeToX(endMs, plot);
  return vs.map((v, i) => [x0 + (i / (vs.length - 1)) * (x1 - x0), chaoToY(v, plot)]);
}

/** A Chao shape such as [2, 1, 4] as n evenly spaced values (piecewise linear). */
export function resampleContour(shape: readonly number[], n: number): number[] {
  if (shape.length === 0) throw new RangeError("empty contour");
  if (!Number.isInteger(n) || n < 2) throw new RangeError(`need at least 2 samples, got ${n}`);
  if (shape.length === 1) return Array.from({ length: n }, () => shape[0] as number);
  return Array.from({ length: n }, (_, i) => {
    const pos = (i / (n - 1)) * (shape.length - 1);
    const k = Math.min(Math.floor(pos), shape.length - 2);
    const f = pos - k;
    const v = (shape[k] as number) * (1 - f) + (shape[k + 1] as number) * f;
    return Math.round(v * 1e9) / 1e9;
  });
}

/** A smooth curve through the points (Catmull-Rom as cubic Béziers). */
export function smoothPath(points: readonly Point[]): string {
  if (points.length < 2) return "";
  if (points.length === 2) return `M${pt(points[0] as Point)}L${pt(points[1] as Point)}`;
  let d = `M${pt(points[0] as Point)}`;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(0, i - 1)] as Point;
    const p1 = points[i] as Point;
    const p2 = points[i + 1] as Point;
    const p3 = points[Math.min(points.length - 1, i + 2)] as Point;
    const c1: Point = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2: Point = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += `C${pt(c1)} ${pt(c2)} ${pt(p2)}`;
  }
  return d;
}
