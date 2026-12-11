import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import { cardById } from "../src/demo/cards";
import { COPY } from "../src/demo/copy";
import type { ExplainedSyllable, Explanation } from "../src/engine/types";
import { announce, describeSyllable, matchLabel } from "../src/readout/summary";

const explanation = fixture as unknown as Explanation;
const card = cardById("yi-bei-shui")!;
const syl = (over: Partial<ExplainedSyllable>): ExplainedSyllable => ({
  ...(explanation.syllables[0] as ExplainedSyllable),
  ...over,
});

describe("matchLabel", () => {
  test("three plain bands, boundaries inclusive at the bottom", () => {
    expect(matchLabel(1)).toBe("Close match");
    expect(matchLabel(0.7)).toBe("Close match");
    expect(matchLabel(0.6999)).toBe("Partial match");
    expect(matchLabel(0.4)).toBe("Partial match");
    expect(matchLabel(0.3999)).toBe("Weak match");
    expect(matchLabel(0)).toBe("Weak match");
  });
});

describe("describeSyllable", () => {
  test("a measured syllable: target, heard, match and advice", () => {
    const d = describeSyllable(
      syl({
        deltas: [
          { kind: "StartHigher", amount: 1.04 },
          { kind: "WiderRange", amount: 0.62 },
        ],
      }),
      card.syllables[0]!,
    );
    expect(d).toEqual({
      text: "一",
      pinyin: "yì",
      target: "Tone 4, falling",
      heard: "Heard tone 4",
      match: { p: explanation.syllables[0]!.p_correct!, label: "Close match" },
      advice: [
        { text: "Start higher", icon: "↑" },
        { text: "Use more of your range", icon: "↕" },
      ],
      measured: true,
    });
  });

  test("an unclear tone says so instead of guessing", () => {
    expect(describeSyllable(syl({ heard: null }), card.syllables[0]!).heard).toBe("Tone unclear");
  });

  test("an unclear tone shows no match word or meter, since they would contradict it", () => {
    const d = describeSyllable(syl({ heard: null, p_correct: 0.9 }), card.syllables[0]!);
    expect(d.heard).toBe("Tone unclear");
    expect(d.match).toBeNull();
  });

  test("a heard tone keeps its match", () => {
    expect(describeSyllable(syl({ heard: "4", p_correct: 0.9 }), card.syllables[0]!).match).not.toBeNull();
  });

  test("a different tone heard is named", () => {
    expect(describeSyllable(syl({ heard: "2" }), card.syllables[0]!).heard).toBe("Heard tone 2");
  });

  test("not measured: no score, no heard tone, no advice, the not-measured line", () => {
    const d = describeSyllable(
      syl({ status: "not_measured", measured: null, p_correct: 0.4, heard: "4" }),
      card.syllables[0]!,
    );
    expect(d.measured).toBe(false);
    expect(d.match).toBeNull();
    expect(d.advice).toEqual([]);
    expect(d.heard).toBe(COPY.notMeasured);
  });

  test("a missing p_correct shows no score either", () => {
    expect(describeSyllable(syl({ p_correct: null }), card.syllables[0]!).match).toBeNull();
  });

  test("a partial syllable is still shown with its score", () => {
    expect(describeSyllable(syl({ status: "partial" }), card.syllables[0]!).match).not.toBeNull();
  });
});

describe("announce", () => {
  test("reads each syllable in order for the live region (the engine's own explanation)", () => {
    const text = announce(explanation, card);
    expect(text).toBe(
      "Result for 一杯水. yì: Tone 4, falling. Heard tone 4. Close match. Use more of your range. " +
        "bēi: Tone 1, high and level. Heard tone 1. Close match. " +
        "shuǐ: Tone 3, low, dipping. Tone unclear.",
    );
  });

  test("reads the not-measured line for a syllable that wasn't measured", () => {
    const e = structuredClone(explanation);
    Object.assign(e.syllables[1]!, { status: "not_measured", measured: null });
    expect(announce(e, card)).toContain(`bēi: Tone 1, high and level. ${COPY.notMeasured} shuǐ:`);
  });

  test("more syllables than the card has are read by their engine label", () => {
    const e = structuredClone(explanation);
    e.syllables.push({ ...e.syllables[0]!, label: "extra" });
    expect(announce(e, card)).toContain("extra: Tone 4");
  });
});

describe("copy", () => {
  const all = JSON.stringify(COPY);
  test("has the brief's exact lines", () => {
    expect(COPY.badge).toBe("Research preview: scores use unfitted starting values.");
    expect(COPY.privacy).toBe("Your voice never leaves this device. No accounts, no analytics, no cookies.");
    expect(COPY.notMeasured).toBe("Couldn't hear a clear tone here. Try again a little louder or closer.");
  });
  test("no em or en dashes, no emoji", () => {
    expect(all).not.toMatch(/[–—]/);
    expect(all).not.toMatch(/\p{Extended_Pictographic}/u);
  });
  test("every error offers the sample", () => {
    for (const line of Object.values(COPY.errors)) expect(line.toLowerCase()).toContain("sample");
  });
});
