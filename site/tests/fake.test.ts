import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import { CARDS, cardById } from "../src/demo/cards";
import { fakeEngine } from "../src/engine/fake";
import { buildRequest } from "../src/engine/request";
import { validateExplanation } from "../src/engine/validate";

const pcm = new Float32Array(16000).map((_, i) => 0.2 * Math.sin(i / 10));
const run = (cardId: string, scenario: Parameters<typeof fakeEngine>[0]) => {
  const e = fakeEngine(scenario);
  const req = JSON.stringify(buildRequest(cardById(cardId)!));
  return validateExplanation(JSON.parse(e.explain(e.analyze(pcm, 16000), "", undefined, req)));
};

describe("the dev-only fake engine", () => {
  test("gives the fixture for 一杯水", () => {
    expect(run("yi-bei-shui", "auto")).toEqual(validateExplanation(fixture));
  });

  test("gives a valid explanation with one syllable per target for every card and scenario", () => {
    for (const c of CARDS) {
      for (const s of ["auto", "good", "advice", "not-measured"] as const) {
        const e = run(c.id, s);
        expect(e.syllables.map((x) => x.expected)).toEqual(c.syllables.map((x) => x.tone));
      }
    }
  });

  test("draws each target in the card's own language", () => {
    // Yoruba ọkọ̀ (M L): a final low falls to 1; Cantonese 一杯水 is not the Mandarin fixture.
    const oko = run("yor-oko-ml", "good").syllables;
    expect([oko[0]?.target[0], oko[1]?.target[0], oko[1]?.target.at(-1)]).toEqual([3, 2, 1]);
    expect(run("yue-jat-bui-seoi", "auto").syllables.map((s) => s.expected)).toEqual(["1", "1", "2"]);
    expect(run("eng-yes-rise", "good").syllables[0]?.target.at(-1)).toBe(5);
  });

  test("good: no advice, close scores", () => {
    for (const s of run("ma2", "good").syllables) {
      expect(s.deltas).toEqual([]);
      expect(s.p_correct).toBeGreaterThanOrEqual(0.7);
    }
  });

  test("advice: the first syllable is told to start higher", () => {
    expect(run("ma4", "advice").syllables[0]?.deltas[0]?.kind).toBe("StartHigher");
  });

  test("not-measured: every syllable not measured, no contour or score", () => {
    for (const s of run("bu-dui", "not-measured").syllables) {
      expect(s.status).toBe("not_measured");
      expect(s.measured).toBeNull();
      expect(s.p_correct).toBeNull();
    }
  });

  test("carries a register_update counting the measured syllables, none when nothing was measured", () => {
    expect(run("bu-dui", "good").register_update.n_syllables).toBe(2);
    expect(run("bu-dui", "not-measured").register_update.n_syllables).toBe(0);
  });

  test("init resolves like wasm-bindgen's", async () => {
    await expect(fakeEngine("auto").default()).resolves.toBeUndefined();
  });
});
