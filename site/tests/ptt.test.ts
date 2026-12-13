import { describe, expect, test } from "bun:test";
import { type Held, HOLD_MS, press, release } from "../src/demo/ptt";
import type { Phase } from "../src/demo/state";

type Kind = Phase["kind"];
const ALL: Kind[] = ["idle", "opening", "recording", "analysing", "result", "error"];
const READY: Kind[] = ["idle", "result", "error"];

describe("press", () => {
  for (const kind of READY) {
    test(`in ${kind} it starts a take and remembers that it did`, () => {
      expect(press(null, kind, 100)).toEqual({ held: { since: 100, started: true }, toggle: true });
    });
  }

  test("while recording it stops the take, and the release that follows does nothing", () => {
    const p = press(null, "recording", 50);
    expect(p).toEqual({ held: { since: 50, started: false }, toggle: true });
    expect(release(p.held, "analysing", 50 + HOLD_MS * 4)).toEqual({ held: null, toggle: false });
  });

  for (const kind of ["opening", "analysing"] as const) {
    test(`while ${kind} it is held but does nothing`, () => {
      expect(press(null, kind, 7)).toEqual({ held: { since: 7, started: false }, toggle: false });
    });
  }

  test("a second press while one is held (Space and the mouse together) is ignored", () => {
    const held: Held = { since: 10, started: true };
    for (const kind of ALL) expect(press(held, kind, 20)).toEqual({ held, toggle: false });
  });
});

describe("release", () => {
  const started: Held = { since: 1000, started: true };

  test("after a hold of HOLD_MS or more, it stops the take it started (push to talk)", () => {
    expect(release(started, "recording", 1000 + HOLD_MS)).toEqual({ held: null, toggle: true });
    expect(release(started, "recording", 1000 + 3000)).toEqual({ held: null, toggle: true });
  });

  test("after a short tap, the take keeps going and stops on its own (tap to record)", () => {
    expect(release(started, "recording", 1000 + HOLD_MS - 1)).toEqual({ held: null, toggle: false });
    expect(release(started, "recording", 1000)).toEqual({ held: null, toggle: false });
  });

  test("while the microphone is still opening (a permission prompt), the take is left to run", () => {
    expect(release(started, "opening", 1000 + HOLD_MS * 10)).toEqual({ held: null, toggle: false });
  });

  for (const kind of ["idle", "analysing", "result", "error"] as const) {
    test(`once the take has already ended (${kind}), it does nothing`, () => {
      expect(release(started, kind, 1000 + HOLD_MS * 2)).toEqual({ held: null, toggle: false });
    });
  }

  test("with nothing held, it does nothing in any phase", () => {
    for (const kind of ALL) expect(release(null, kind, 5000)).toEqual({ held: null, toggle: false });
  });

  test("a clock that went backwards counts as a short tap, never a hold", () => {
    expect(release(started, "recording", 500)).toEqual({ held: null, toggle: false });
  });

  test("is deterministic: the same inputs give the same answer", () => {
    const a = release(started, "recording", 1000 + HOLD_MS);
    const b = release(started, "recording", 1000 + HOLD_MS);
    expect(a).toEqual(b);
  });
});

describe("a full hold, end to end", () => {
  test("press in idle, hold, release while recording: exactly two toggles", () => {
    const down = press(null, "idle", 0);
    const up = release(down.held, "recording", 900);
    expect([down.toggle, up.toggle]).toEqual([true, true]);
  });

  test("press in idle, quick tap: one toggle, the take runs on", () => {
    const down = press(null, "idle", 0);
    const up = release(down.held, "recording", 120);
    expect([down.toggle, up.toggle]).toEqual([true, false]);
  });

  test("HOLD_MS is long enough to tell a tap from a hold, short enough to feel instant", () => {
    expect(HOLD_MS).toBeGreaterThanOrEqual(200);
    expect(HOLD_MS).toBeLessThanOrEqual(400);
  });
});
