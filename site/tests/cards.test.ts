import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { CARDS, cardById, DEFAULT_CARD, glyphShape, TONE_NAMES } from "../src/demo/cards";
import { buildRequest } from "../src/engine/request";

const PACK = readFileSync(join(import.meta.dir, "../../packs/cmn/cmn.toml"), "utf8");

/** The citation `chao = [...]` of each `[[tone]]` in the pack. */
function citation(): Record<string, number[]> {
  const out: Record<string, number[]> = {};
  for (const m of PACK.matchAll(/\[\[tone\]\]\s*\nid = "(\d)"\s*\nname = [^\n]*\nchao = \[([^\]]*)\]/g)) {
    out[m[1] as string] = (m[2] as string).split(",").map(Number);
  }
  return out;
}

describe("cards", () => {
  test("are the seven the brief lists, in order, with their tones", () => {
    expect(
      CARDS.map((c) => [c.hanzi, c.syllables.map((s) => s.pinyin).join(" "), c.syllables.map((s) => s.tone).join(" ")]),
    ).toEqual([
      ["妈", "mā", "1"],
      ["麻", "má", "2"],
      ["马", "mǎ", "3"],
      ["骂", "mà", "4"],
      ["一杯水", "yì bēi shuǐ", "4 1 3"],
      ["水果", "shuí guǒ", "2 3"],
      ["不对", "bú duì", "2 4"],
    ]);
  });

  test("have one syllable per character and unique ids", () => {
    for (const c of CARDS) expect(c.syllables.map((s) => s.hanzi).join("")).toBe(c.hanzi);
    expect(new Set(CARDS.map((c) => c.id)).size).toBe(CARDS.length);
  });

  test("labels are plain ASCII pinyin", () => {
    for (const c of CARDS) for (const s of c.syllables) expect(s.label).toMatch(/^[a-z]+$/);
  });

  test("every card has an English gloss", () => {
    for (const c of CARDS) expect(c.gloss.length).toBeGreaterThan(0);
  });

  test("the 一杯水 card carries the synthetic sample, labelled as synthetic", () => {
    const c = cardById("yi-bei-shui");
    expect(c?.sample).toEqual({ url: "/samples/spoken-413.wav", synthetic: true });
  });

  test("the page opens on 一杯水: three syllables, with the sample (a lone level tone grades worst cold)", () => {
    expect(DEFAULT_CARD.id).toBe("yi-bei-shui");
    expect(DEFAULT_CARD.syllables).toHaveLength(3);
    expect(DEFAULT_CARD.sample).toBeDefined();
    expect(CARDS).toContain(DEFAULT_CARD);
  });

  test("cardById returns undefined for an unknown id", () => {
    expect(cardById("nope")).toBeUndefined();
  });

  test("every tone has a plain-English name", () => {
    expect(Object.keys(TONE_NAMES).sort()).toEqual(["1", "2", "3", "4", "5"]);
  });
});

describe("glyphShape", () => {
  const pack = citation();

  test("the pack's citation shapes for tones 1, 2 and 4 in any position", () => {
    expect(Object.keys(pack).sort()).toEqual(["1", "2", "3", "4"]);
    for (const tone of ["1", "2", "4"]) {
      expect(glyphShape(tone, true)).toEqual(pack[tone] as number[]);
      expect(glyphShape(tone, false)).toEqual(pack[tone] as number[]);
    }
  });

  test("a final tone 3 is the full dip; a non-final one the half-third the pack weights most", () => {
    expect(glyphShape("3", true)).toEqual(pack["3"] as number[]);
    expect(PACK).toContain("mixture = [ { chao = [2, 1], weight = 0.75 }");
    expect(glyphShape("3", false)).toEqual([2, 1]);
  });

  test("an unknown tone throws", () => {
    expect(() => glyphShape("9", true)).toThrow();
  });
});

describe("buildRequest", () => {
  test("is the request the engine grades for 一杯水, as the Python tests write it", () => {
    expect(buildRequest(cardById("yi-bei-shui")!)).toEqual({
      grading: { accent: "cmn-standard", style: null, style_weight: 0.0 },
      intended: {
        id: "intended",
        targets: [
          { tone: "4", lexical_variants: [], label: "yi" },
          { tone: "1", lexical_variants: [], label: "bei" },
          { tone: "3", lexical_variants: [], label: "shui" },
        ],
      },
      distractors: [],
      external: [],
      compare_accents: [],
    });
  });

  test("grades only against the card's stated tones (one target per syllable)", () => {
    for (const c of CARDS) {
      expect(buildRequest(c).intended.targets.map((t) => t.tone)).toEqual(c.syllables.map((s) => s.tone));
    }
  });
});
