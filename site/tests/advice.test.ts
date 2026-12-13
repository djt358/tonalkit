import { describe, expect, test } from "bun:test";
import { DELTA_KINDS, type DeltaKind } from "../src/engine/types";
import { adviceFor, adviceIcon, LEVEL_KINDS, shownDeltas, topAdvice, topDeltas } from "../src/readout/advice";

const EXPECTED: Record<DeltaKind, string> = {
  StartHigher: "Start higher",
  StartLower: "Start lower",
  EndHigher: "End higher",
  EndLower: "End lower",
  TurnEarlier: "Turn earlier",
  TurnLater: "Turn later",
  WiderRange: "Use more of your range",
  NarrowerRange: "Keep it tighter",
};

describe("adviceFor", () => {
  test("covers every DeltaKind with its exact text", () => {
    expect([...DELTA_KINDS].sort() as string[]).toEqual(Object.keys(EXPECTED).sort());
    for (const kind of DELTA_KINDS) expect(adviceFor({ kind, amount: 1 })).toBe(EXPECTED[kind]);
  });

  test("text does not depend on the amount", () => {
    expect(adviceFor({ kind: "StartHigher", amount: 0.1 })).toBe("Start higher");
    expect(adviceFor({ kind: "StartHigher", amount: 9 })).toBe("Start higher");
  });

  test("an unknown kind throws instead of showing nothing", () => {
    expect(() => adviceFor({ kind: "Louder" as DeltaKind, amount: 1 })).toThrow();
  });
});

describe("topAdvice", () => {
  test("no deltas gives no advice", () => {
    expect(topAdvice([])).toEqual([]);
  });

  test("keeps at most two, largest amount first", () => {
    const deltas = [
      { kind: "EndLower" as const, amount: 0.4 },
      { kind: "StartHigher" as const, amount: 1.2 },
      { kind: "TurnLater" as const, amount: 0.9 },
    ];
    expect(topAdvice(deltas)).toEqual(["Start higher", "Turn later"]);
  });

  test("one delta gives one line", () => {
    expect(topAdvice([{ kind: "WiderRange", amount: 1.23 }])).toEqual(["Use more of your range"]);
  });

  test("ties keep the engine's order", () => {
    const deltas = [
      { kind: "EndHigher" as const, amount: 0.5 },
      { kind: "StartLower" as const, amount: 0.5 },
    ];
    expect(topAdvice(deltas)).toEqual(["End higher", "Start lower"]);
  });

  test("a repeated kind is said once", () => {
    const deltas = [
      { kind: "StartHigher" as const, amount: 1 },
      { kind: "StartHigher" as const, amount: 0.8 },
      { kind: "EndLower" as const, amount: 0.3 },
    ];
    expect(topAdvice(deltas)).toEqual(["Start higher", "End lower"]);
  });

  test("does not reorder the caller's array", () => {
    const deltas = [
      { kind: "EndLower" as const, amount: 0.1 },
      { kind: "StartHigher" as const, amount: 2 },
    ];
    topAdvice(deltas);
    expect(deltas[0]?.kind).toBe("EndLower");
  });
});

describe("topDeltas", () => {
  test("the deltas behind topAdvice, largest first, kinds unique, at most two", () => {
    const deltas = [
      { kind: "EndLower" as const, amount: 0.4 },
      { kind: "StartHigher" as const, amount: 1.2 },
      { kind: "StartHigher" as const, amount: 0.9 },
      { kind: "TurnLater" as const, amount: 0.5 },
    ];
    expect(topDeltas(deltas)).toEqual([
      { kind: "StartHigher", amount: 1.2 },
      { kind: "TurnLater", amount: 0.5 },
    ]);
  });
});

describe("adviceIcon", () => {
  test("points the way the advice says, for every kind", () => {
    const want: Record<DeltaKind, string> = {
      StartHigher: "↑",
      EndHigher: "↑",
      StartLower: "↓",
      EndLower: "↓",
      TurnEarlier: "←",
      TurnLater: "→",
      WiderRange: "↕",
      NarrowerRange: "→←",
    };
    for (const kind of DELTA_KINDS) expect(adviceIcon(kind)).toBe(want[kind]);
  });
});

describe("shownDeltas", () => {
  const level = [
    { kind: "StartHigher" as const, amount: 1.5 },
    { kind: "StartLower" as const, amount: 1.4 },
    { kind: "EndHigher" as const, amount: 1.3 },
    { kind: "EndLower" as const, amount: 1.2 },
  ];
  const shape = [
    { kind: "TurnEarlier" as const, amount: 0.5 },
    { kind: "TurnLater" as const, amount: 0.45 },
    { kind: "WiderRange" as const, amount: 0.4 },
    { kind: "NarrowerRange" as const, amount: 0.3 },
  ];

  test("the level kinds are exactly start and end, higher and lower", () => {
    expect([...LEVEL_KINDS].sort()).toEqual(["EndHigher", "EndLower", "StartHigher", "StartLower"]);
  });

  test("a one-syllable card drops level advice: a cold register says nothing about absolute level", () => {
    for (const d of level) expect(shownDeltas([d], 1)).toEqual([]);
  });

  test("a one-syllable card keeps turn and range advice, which fill the freed places", () => {
    for (const d of shape) expect(shownDeltas([d], 1)).toEqual([d]);
    expect(shownDeltas([...level, ...shape], 1).map((d) => d.kind)).toEqual(["TurnEarlier", "TurnLater"]);
  });

  test("cards of two or more syllables keep level advice (the syllables share one register)", () => {
    for (const n of [2, 3]) {
      expect(shownDeltas([...level, ...shape], n)).toEqual(topDeltas([...level, ...shape]));
      expect(shownDeltas([level[0]!], n)).toEqual([level[0]!]);
    }
  });
});
