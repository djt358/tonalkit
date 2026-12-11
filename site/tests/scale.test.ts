import { describe, expect, test } from "bun:test";
import {
  CHAO_MAX,
  CHAO_MIN,
  chaoToY,
  contourPoints,
  makePlot,
  pitchPath,
  pitchSegments,
  resampleContour,
  smoothPath,
  timeToX,
} from "../src/readout/scale";

const plot = makePlot({ left: 40, right: 640, top: 20, bottom: 220, durationMs: 1000 });

describe("chaoToY", () => {
  test("Chao 5 is near the top, Chao 1 near the bottom, inside the margins", () => {
    expect(chaoToY(CHAO_MAX, plot)).toBe(20);
    expect(chaoToY(CHAO_MIN, plot)).toBe(220);
    expect(chaoToY(5, plot)).toBeGreaterThan(20);
    expect(chaoToY(1, plot)).toBeLessThan(220);
  });

  test("is linear: equal Chao steps are equal pixel steps, higher pitch is smaller y", () => {
    const step = chaoToY(2, plot) - chaoToY(3, plot);
    expect(step).toBeGreaterThan(0);
    expect(chaoToY(3, plot) - chaoToY(4, plot)).toBeCloseTo(step, 9);
    expect(chaoToY(3, plot)).toBeCloseTo(120, 9);
  });

  test("clamps values outside the scale to its edges", () => {
    expect(chaoToY(9, plot)).toBe(20);
    expect(chaoToY(-3, plot)).toBe(220);
  });

  test("throws on non-finite values", () => {
    expect(() => chaoToY(Number.NaN, plot)).toThrow();
    expect(() => chaoToY(Number.POSITIVE_INFINITY, plot)).toThrow();
  });
});

describe("timeToX", () => {
  test("maps 0 to the left edge and the duration to the right edge", () => {
    expect(timeToX(0, plot)).toBe(40);
    expect(timeToX(1000, plot)).toBe(640);
    expect(timeToX(250, plot)).toBe(190);
  });

  test("clamps outside the utterance", () => {
    expect(timeToX(-50, plot)).toBe(40);
    expect(timeToX(5000, plot)).toBe(640);
  });

  test("a zero-length utterance does not divide by zero", () => {
    const empty = makePlot({ left: 0, right: 100, top: 0, bottom: 100, durationMs: 0 });
    expect(timeToX(0, empty)).toBe(0);
    expect(Number.isFinite(timeToX(10, empty))).toBe(true);
  });

  test("throws on non-finite values", () => {
    expect(() => timeToX(Number.NaN, plot)).toThrow();
  });
});

describe("pitchSegments", () => {
  const f = (t: number, chao: number | null) => ({ t_ms: t, chao, voiced_p: chao === null ? 0 : 0.9 });

  test("an unbroken run is one segment", () => {
    const segs = pitchSegments([f(0, 3), f(10, 3.5), f(20, 4)], plot);
    expect(segs).toHaveLength(1);
    expect(segs[0]).toHaveLength(3);
  });

  test("null frames split the trace", () => {
    const segs = pitchSegments([f(0, 3), f(10, 3), f(20, null), f(30, 4), f(40, 4.2)], plot);
    expect(segs).toHaveLength(2);
    expect(segs[1]?.[0]?.[0]).toBe(timeToX(30, plot));
  });

  test("isolated single voiced frames are dropped (nothing to draw)", () => {
    expect(pitchSegments([f(0, null), f(10, 3), f(20, null)], plot)).toEqual([]);
  });

  test("leading and trailing nulls are ignored", () => {
    expect(pitchSegments([f(0, null), f(10, 2), f(20, 2), f(30, null)], plot)).toHaveLength(1);
  });

  test("empty input gives no segments", () => {
    expect(pitchSegments([], plot)).toEqual([]);
  });
});

describe("pitchPath", () => {
  test("each segment starts with a move, so gaps are not bridged", () => {
    const frames = [
      { t_ms: 0, chao: 3, voiced_p: 1 },
      { t_ms: 10, chao: 3, voiced_p: 1 },
      { t_ms: 20, chao: null, voiced_p: 0 },
      { t_ms: 30, chao: 4, voiced_p: 1 },
      { t_ms: 40, chao: 4, voiced_p: 1 },
    ];
    const d = pitchPath(frames, plot);
    expect(d.match(/M/g)).toHaveLength(2);
    expect(d).not.toContain("NaN");
  });

  test("an all-unvoiced trace is an empty path", () => {
    expect(pitchPath([{ t_ms: 0, chao: null, voiced_p: 0 }], plot)).toBe("");
  });
});

describe("contourPoints", () => {
  test("spreads values evenly from start to end", () => {
    const pts = contourPoints([1, 3, 5], 0, 1000, plot);
    expect(pts.map((p) => p[0])).toEqual([40, 340, 640]);
    expect(pts[1]?.[1]).toBeCloseTo(chaoToY(3, plot), 9);
  });

  test("a single value is a flat line across the span", () => {
    const pts = contourPoints([4], 0, 500, plot);
    expect(pts).toHaveLength(2);
    expect(pts[0]?.[1]).toBe(pts[1]?.[1]);
  });

  test("no values gives no points", () => {
    expect(contourPoints([], 0, 500, plot)).toEqual([]);
  });
});

describe("resampleContour", () => {
  test("interpolates a Chao shape to n evenly spaced values", () => {
    expect(resampleContour([5, 1], 5)).toEqual([5, 4, 3, 2, 1]);
    expect(resampleContour([2, 1, 4], 5)).toEqual([2, 1.5, 1, 2.5, 4]);
  });

  test("a level shape stays level", () => {
    expect(resampleContour([5, 5], 3)).toEqual([5, 5, 5]);
  });

  test("one value repeats", () => {
    expect(resampleContour([3], 4)).toEqual([3, 3, 3, 3]);
  });

  test("rejects n < 2 and empty shapes", () => {
    expect(() => resampleContour([1, 2], 1)).toThrow();
    expect(() => resampleContour([], 4)).toThrow();
  });
});

describe("smoothPath", () => {
  test("starts at the first point and ends at the last", () => {
    const d = smoothPath([
      [0, 10],
      [50, 0],
      [100, 10],
    ]);
    expect(d.startsWith("M0 10")).toBe(true);
    expect(d.endsWith("100 10")).toBe(true);
  });

  test("two points are a straight line", () => {
    expect(
      smoothPath([
        [0, 0],
        [10, 5],
      ]),
    ).toBe("M0 0L10 5");
  });

  test("fewer than two points is empty", () => {
    expect(smoothPath([[1, 1]])).toBe("");
    expect(smoothPath([])).toBe("");
  });

  test("rounds to a tenth of a pixel", () => {
    expect(
      smoothPath([
        [0.123, 0.456],
        [1.987, 2.0],
      ]),
    ).toBe("M0.1 0.5L2 2");
  });
});
