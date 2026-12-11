import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import fixture from "../../fixtures/spoken-413.explain.json";
import { ExplanationError, parseExplanation, validateExplanation } from "../src/engine/validate";

const good = () =>
  structuredClone(fixture) as unknown as Record<string, unknown> & {
    pitch: Record<string, unknown>[];
    syllables: Record<string, unknown>[];
  };

describe("the fixture (the engine's own, fixtures/spoken-413.explain.json)", () => {
  test("is a valid explanation of 3 syllables, tones 4 1 3, labels yi bei shui", () => {
    const e = validateExplanation(good());
    expect(e.syllables.map((s) => s.expected)).toEqual(["4", "1", "3"]);
    expect(e.syllables.map((s) => s.label)).toEqual(["yi", "bei", "shui"]);
    expect(e.duration_ms).toBe(e.pitch.length * e.frame_ms);
    expect(e.syllables[0]!.deltas.map((d) => d.kind)).toEqual(["WiderRange"]);
    for (const s of e.syllables) {
      for (const v of [...s.target, ...(s.measured ?? [])]) {
        expect(v).toBeGreaterThanOrEqual(1);
        expect(v).toBeLessThanOrEqual(5);
      }
    }
  });

  test("is the only copy: nothing under site/ carries a hand-written explanation", () => {
    const glob = new Bun.Glob("{src,tests,public}/**/*.json");
    const copies = [...glob.scanSync(join(import.meta.dir, ".."))].filter((f) =>
      readFileSync(join(import.meta.dir, "..", f), "utf8").includes("tonalkit.explain.v1"),
    );
    expect(copies).toEqual([]);
  });

  test("carries the register to analyse the next take with", () => {
    expect(validateExplanation(good()).register_update).toEqual(fixture.register_update);
    expect(fixture.register_update.n_syllables).toBe(3);
  });

  test("parses from text", () => {
    expect(parseExplanation(JSON.stringify(fixture)).syllables).toHaveLength(3);
  });
});

type Path = (string | number)[];
const DROP = Symbol("drop");

/** A copy of the fixture with the value at `path` replaced (or removed, for DROP). */
function withValue(path: Path, value: unknown) {
  const e = good() as Record<string | number, unknown>;
  let at = e;
  for (const key of path.slice(0, -1)) at = at[key] as Record<string | number, unknown>;
  const last = path[path.length - 1] as string | number;
  if (value === DROP) delete at[last];
  else at[last] = value;
  return e;
}

describe("rejects", () => {
  const cases: [string, Path, unknown][] = [
    ["another schema", ["schema"], "tonekit.assessment.v1"],
    ["a missing schema", ["schema"], DROP],
    ["a non-finite duration", ["duration_ms"], Number.POSITIVE_INFINITY],
    ["a negative duration", ["duration_ms"], -1],
    ["a zero frame size", ["frame_ms"], 0],
    ["a missing frame size", ["frame_ms"], DROP],
    ["pitch that is not a list", ["pitch"], {}],
    ["a NaN pitch time", ["pitch", 3, "t_ms"], Number.NaN],
    ["a NaN chao (null is the only gap)", ["pitch", 3, "chao"], Number.NaN],
    ["a string chao", ["pitch", 3, "chao"], "3"],
    ["voiced_p outside 0..1", ["pitch", 3, "voiced_p"], 1.5],
    ["syllables that are not a list", ["syllables"], null],
    ["a syllable ending before it starts", ["syllables", 0, "end_ms"], 10],
    ["an infinite span", ["syllables", 0, "end_ms"], Number.POSITIVE_INFINITY],
    ["p_correct above 1", ["syllables", 0, "p_correct"], 1.2],
    ["a NaN p_correct", ["syllables", 0, "p_correct"], Number.NaN],
    ["a non-string expected tone", ["syllables", 0, "expected"], 4],
    ["a non-string heard tone", ["syllables", 0, "heard"], 4],
    ["a missing target", ["syllables", 1, "target"], null],
    ["a target with NaN", ["syllables", 1, "target"], [1, Number.NaN]],
    ["a one-value target", ["syllables", 1, "target"], [3]],
    ["a measured contour with infinity", ["syllables", 1, "measured"], [1, 2, Number.POSITIVE_INFINITY]],
    ["an unknown delta kind", ["syllables", 0, "deltas"], [{ kind: "Louder", amount: 1 }]],
    ["a NaN delta amount", ["syllables", 0, "deltas"], [{ kind: "StartHigher", amount: Number.NaN }]],
    ["an unknown status", ["syllables", 0, "status"], "great"],
    ["a NaN overall", ["overall"], Number.NaN],
    ["a zero rank", ["intended_rank"], 0],
    ["a fractional rank", ["intended_rank"], 1.5],
    ["a missing register_update", ["register_update"], DROP],
    ["a null register_update", ["register_update"], null],
    ["a NaN register floor", ["register_update", "floor_st"], Number.NaN],
    ["an infinite register median", ["register_update", "median_st"], Number.POSITIVE_INFINITY],
    ["a string register ceiling", ["register_update", "ceil_st"], "24"],
    ["a missing register ceiling", ["register_update", "ceil_st"], DROP],
    ["a negative register count", ["register_update", "n_syllables"], -1],
    ["a fractional register count", ["register_update", "n_syllables"], 2.5],
  ];
  for (const [name, path, value] of cases) {
    test(name, () => expect(() => validateExplanation(withValue(path, value))).toThrow(ExplanationError));
  }

  test("text that is not JSON", () => {
    expect(() => parseExplanation("{nope")).toThrow(ExplanationError);
  });

  test("a non-object", () => {
    expect(() => validateExplanation(null)).toThrow(ExplanationError);
    expect(() => validateExplanation([])).toThrow(ExplanationError);
    expect(() => validateExplanation("x")).toThrow(ExplanationError);
  });
});

describe("accepts", () => {
  test("a not-measured syllable with no measured contour, p_correct or heard", () => {
    const e = good();
    Object.assign(e.syllables[2] as object, {
      status: "not_measured",
      measured: null,
      p_correct: null,
      heard: null,
      deltas: [],
    });
    expect(validateExplanation(e).syllables[2]?.status).toBe("not_measured");
  });

  test("a null overall and rank", () => {
    const e = good();
    e.overall = null;
    e.intended_rank = null;
    expect(validateExplanation(e).overall).toBeNull();
  });

  test("a register_update with no syllables (nothing measured)", () => {
    const e = good();
    (e.register_update as Record<string, unknown>).n_syllables = 0;
    expect(validateExplanation(e).register_update.n_syllables).toBe(0);
  });

  test("a null label", () => {
    const e = good();
    (e.syllables[0] as Record<string, unknown>).label = null;
    expect(validateExplanation(e).syllables[0]?.label).toBeNull();
  });

  test("extra fields (forward compatible), and drops them from the result", () => {
    const e = good();
    e.future = 1;
    expect("future" in validateExplanation(e)).toBe(false);
  });
});
