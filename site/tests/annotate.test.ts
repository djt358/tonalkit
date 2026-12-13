import { describe, expect, test } from "bun:test";
import type { ExplainedSyllable, Explanation } from "../src/engine/types";
import { adviceArrow, MIN_ARROW, viewWindow, WINDOW_PAD_MS } from "../src/readout/annotate";
import { chaoToY, makePlot, timeToX } from "../src/readout/scale";

const plot = makePlot({ left: 0, right: 1000, top: 0, bottom: 500, durationMs: 1000 });
const syl = (over: Partial<ExplainedSyllable> = {}): ExplainedSyllable => ({
  label: "x",
  expected: "4",
  heard: "4",
  p_correct: 0.5,
  start_ms: 200,
  end_ms: 600,
  measured: [3, 2.5, 2, 1.5, 1],
  target: [5, 4, 3, 2, 1],
  deltas: [],
  status: "measured",
  ...over,
});

describe("viewWindow", () => {
  const e = (syllables: ExplainedSyllable[], duration_ms = 3000) =>
    ({ duration_ms, syllables }) as unknown as Explanation;

  test("the syllables plus padding, so pre-roll and trailing silence don't squash them", () => {
    expect(viewWindow(e([syl({ start_ms: 500, end_ms: 900 }), syl({ start_ms: 1000, end_ms: 1400 })]))).toEqual({
      startMs: 500 - WINDOW_PAD_MS,
      endMs: 1400 + WINDOW_PAD_MS,
    });
  });

  test("clamped to the recording", () => {
    expect(viewWindow(e([syl({ start_ms: 50, end_ms: 2990 })]))).toEqual({ startMs: 0, endMs: 3000 });
  });

  test("no syllables shows the whole recording", () => {
    expect(viewWindow(e([], 1200))).toEqual({ startMs: 0, endMs: 1200 });
  });
});

describe("adviceArrow", () => {
  test("start higher: an upward arrow at the start, from your pitch to the target's", () => {
    const a = adviceArrow({ kind: "StartHigher", amount: 2 }, syl(), plot);
    expect(a).toEqual({
      x1: timeToX(200, plot),
      y1: chaoToY(3, plot),
      x2: timeToX(200, plot),
      y2: chaoToY(5, plot),
    });
  });

  test("end lower: a downward arrow at the end", () => {
    const a = adviceArrow({ kind: "EndLower", amount: 1 }, syl({ measured: [5, 4, 3, 2, 2] }), plot);
    expect(a?.x1).toBe(timeToX(600, plot));
    expect(a?.y2).toBeGreaterThan(a?.y1 as number);
  });

  test("the arrow is at least MIN_ARROW long and points the way the advice says", () => {
    const up = adviceArrow({ kind: "StartHigher", amount: 0.1 }, syl({ measured: [5, 4, 3, 2, 1] }), plot);
    expect(up && up.y1 - up.y2).toBe(MIN_ARROW);
    const down = adviceArrow({ kind: "StartLower", amount: 0.1 }, syl({ measured: [5, 4, 3, 2, 1] }), plot);
    expect(down && down.y2 - down.y1).toBe(MIN_ARROW);
  });

  test("turn earlier and later: a level arrow at your turning point", () => {
    const dip = syl({ measured: [2, 1.5, 1, 2.5, 4], target: [2, 1, 1.5, 3, 4] });
    const early = adviceArrow({ kind: "TurnEarlier", amount: 1 }, dip, plot);
    const turnX = timeToX(200 + 0.5 * 400, plot);
    expect(early).toEqual({ x1: turnX, y1: chaoToY(1, plot), x2: turnX - MIN_ARROW, y2: chaoToY(1, plot) });
    const late = adviceArrow({ kind: "TurnLater", amount: 1 }, dip, plot);
    expect(late?.x2).toBe(turnX + MIN_ARROW);
  });

  test("range advice has no arrow (the text says it)", () => {
    expect(adviceArrow({ kind: "WiderRange", amount: 1 }, syl(), plot)).toBeNull();
    expect(adviceArrow({ kind: "NarrowerRange", amount: 1 }, syl(), plot)).toBeNull();
  });

  test("no measured contour, no arrow", () => {
    expect(adviceArrow({ kind: "StartHigher", amount: 1 }, syl({ measured: null }), plot)).toBeNull();
  });
});
