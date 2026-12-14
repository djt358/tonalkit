import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import { type Card, cardById } from "../src/demo/cards";
import { COPY } from "../src/demo/copy";
import { languageById } from "../src/demo/languages";
import type { ExplainedSyllable, Explanation } from "../src/engine/types";
import { announce, describeSyllable, matchLabel } from "../src/readout/summary";

const explanation = fixture as unknown as Explanation;
const card = cardById("yi-bei-shui")!;
const cmn = languageById("cmn");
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
      3,
      cmn,
    );
    expect(d).toEqual({
      text: "一",
      roman: "yì",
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
    expect(describeSyllable(syl({ heard: null }), card.syllables[0]!, 3, cmn).heard).toBe("Not clearly one tone");
  });

  test("an unclear tone still shows how close the shape is, labelled as the shape, not a match", () => {
    for (const [p, label] of [
      [0.9, "Shape: close"],
      [0.7, "Shape: close"],
      [0.55, "Shape: fair"],
      [0.4, "Shape: fair"],
      [0.2, "Shape: off"],
    ] as const) {
      const d = describeSyllable(syl({ heard: null, p_correct: p }), card.syllables[0]!, 3, cmn);
      expect(d.heard).toBe("Not clearly one tone");
      expect(d.match).toEqual({ p, label });
    }
  });

  test("an unclear tone never says match (it would contradict the heard line)", () => {
    const d = describeSyllable(syl({ heard: null, p_correct: 0.95 }), card.syllables[0]!, 3, cmn);
    expect(`${d.heard} ${d.match?.label}`).not.toMatch(/match|unclear/i);
  });

  test("an unclear tone on a partial syllable shows its shape too", () => {
    const d = describeSyllable(syl({ heard: null, p_correct: 0.8, status: "partial" }), card.syllables[0]!, 3, cmn);
    expect(d.match).toEqual({ p: 0.8, label: "Shape: close" });
    expect(d.measured).toBe(true);
  });

  test("an unclear tone with no p_correct shows no meter", () => {
    expect(describeSyllable(syl({ heard: null, p_correct: null }), card.syllables[0]!, 3, cmn).match).toBeNull();
  });

  test("a not-measured syllable shows no score even with heard null and a p_correct", () => {
    const d = describeSyllable(
      syl({ status: "not_measured", heard: null, p_correct: 0.9, measured: null }),
      card.syllables[0]!,
      3,
      cmn,
    );
    expect(d.match).toBeNull();
    expect(d.heard).toBe(COPY.notMeasured);
  });

  test("a one-syllable card drops level advice and keeps the rest", () => {
    const deltas = [
      { kind: "StartHigher" as const, amount: 1.2 },
      { kind: "EndHigher" as const, amount: 1.1 },
      { kind: "WiderRange" as const, amount: 0.5 },
    ];
    const ma = cardById("ma1")!.syllables[0]!;
    expect(describeSyllable(syl({ deltas }), ma, 1, cmn).advice.map((a) => a.text)).toEqual(["Use more of your range"]);
    expect(describeSyllable(syl({ deltas }), card.syllables[0]!, 3, cmn).advice.map((a) => a.text)).toEqual([
      "Start higher",
      "End higher",
    ]);
  });

  test("a heard tone keeps its match", () => {
    expect(describeSyllable(syl({ heard: "4", p_correct: 0.9 }), card.syllables[0]!, 3, cmn).match).not.toBeNull();
  });

  test("a different tone heard is named", () => {
    expect(describeSyllable(syl({ heard: "2" }), card.syllables[0]!, 3, cmn).heard).toBe("Heard tone 2");
  });

  test("not measured: no score, no heard tone, no advice, the not-measured line", () => {
    const d = describeSyllable(
      syl({ status: "not_measured", measured: null, p_correct: 0.4, heard: "4" }),
      card.syllables[0]!,
      3,
      cmn,
    );
    expect(d.measured).toBe(false);
    expect(d.match).toBeNull();
    expect(d.advice).toEqual([]);
    expect(d.heard).toBe(COPY.notMeasured);
  });

  test("a missing p_correct shows no score either", () => {
    expect(describeSyllable(syl({ p_correct: null }), card.syllables[0]!, 3, cmn).match).toBeNull();
  });

  test("a partial syllable is still shown with its score", () => {
    expect(describeSyllable(syl({ status: "partial" }), card.syllables[0]!, 3, cmn).match).not.toBeNull();
  });
});

describe("describeSyllable in other languages", () => {
  test("Cantonese tones are numbered, with Cantonese names", () => {
    const si5 = cardById("yue-si5")!.syllables[0]!;
    const d = describeSyllable(syl({ expected: "5", heard: "6" }), si5, 1, languageById("yue"));
    expect([d.text, d.roman, d.target, d.heard]).toEqual(["市", "si5", "Tone 5, low rising", "Heard tone 6"]);
  });

  test("Yoruba tones are named, not numbered", () => {
    const ko = cardById("yor-ko-h")!.syllables[0]!;
    const d = describeSyllable(syl({ expected: "H", heard: "M" }), ko, 1, languageById("yor"));
    expect([d.text, d.roman, d.target, d.heard]).toEqual(["kọ́", "kọ́", "High tone", "Heard: mid tone"]);
  });

  test("English names the intonation", () => {
    const yes = cardById("eng-yes-rise")!.syllables[0]!;
    const d = describeSyllable(syl({ expected: "rise", heard: "fall" }), yes, 1, languageById("eng"));
    expect([d.target, d.heard]).toEqual(["Rising, as in a question", "Heard: falling, as in a statement"]);
  });

  test("a heard tone the language does not name is still said", () => {
    expect(describeSyllable(syl({ heard: "X" }), undefined, 1, languageById("yor")).heard).toBe("Heard: x");
  });
});

describe("announce", () => {
  test("reads each syllable in order for the live region (the engine's own explanation)", () => {
    const text = announce(explanation, card);
    expect(text).toBe(
      "Result for 一杯水. yì: Tone 4, falling. Heard tone 4. Close match. Use more of your range. " +
        "bēi: Tone 1, high and level. Heard tone 1. Close match. " +
        "shuǐ: Tone 3, low, dipping. Not clearly one tone. Shape: close.",
    );
  });

  test("reads the not-measured line for a syllable that wasn't measured", () => {
    const e = structuredClone(explanation);
    Object.assign(e.syllables[1]!, { status: "not_measured", measured: null });
    expect(announce(e, card)).toContain(`bēi: Tone 1, high and level. ${COPY.notMeasured} shuǐ:`);
  });

  test("a one-syllable card's reading leaves out level advice, as the chip does", () => {
    const ma = cardById("ma1")!;
    const e = structuredClone(explanation);
    e.syllables = [
      {
        ...e.syllables[1]!,
        label: "ma",
        heard: null,
        p_correct: 0.8,
        deltas: [
          { kind: "StartHigher", amount: 1 },
          { kind: "TurnLater", amount: 0.5 },
        ],
      },
    ];
    expect(announce(e, ma)).toBe(
      "Result for 妈. mā: Tone 1, high and level. Not clearly one tone. Shape: close. Turn later.",
    );
  });

  test("a card ending in its own punctuation keeps it, with no full stop after", () => {
    const yes = cardById("eng-yes-rise") as Card;
    const e = { ...explanation, syllables: [{ ...explanation.syllables[0]!, expected: "rise", heard: "rise" }] };
    expect(announce(e, yes)).toMatch(
      /^Result for Yes\? yes: Rising, as in a question\. Heard: rising, as in a question\./,
    );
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
