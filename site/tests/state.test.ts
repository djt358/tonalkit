import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import { CAP_MS, MAX_CAP_MS, type Phase, SILENCE_MS, SPEECH_DB, step } from "../src/demo/state";
import type { Explanation } from "../src/engine/types";

const explanation = fixture as unknown as Explanation;
const idle: Phase = { kind: "idle" };
const recording = (startedAt = 0, over: Partial<Extract<Phase, { kind: "recording" }>> = {}): Phase => ({
  kind: "recording",
  startedAt,
  capMs: CAP_MS,
  heardSpeech: false,
  lastLoudAt: null,
  level: 0,
  ...over,
});
const LOUD = SPEECH_DB + 10;
const QUIET = SPEECH_DB - 10;

describe("starting", () => {
  test("a tap in idle asks for the microphone", () => {
    expect(step(idle, { type: "toggle", now: 0 })).toEqual({ kind: "opening" });
  });

  test("the microphone opening starts the take at that moment", () => {
    expect(step({ kind: "opening" }, { type: "micReady", now: 1234 })).toEqual(recording(1234));
  });

  test("taps while the microphone is opening are ignored", () => {
    expect(step({ kind: "opening" }, { type: "toggle", now: 5 })).toEqual({ kind: "opening" });
  });

  for (const error of ["blocked", "no-mic", "unsupported"] as const) {
    test(`a microphone failure (${error}) is an error with that kind`, () => {
      expect(step({ kind: "opening" }, { type: "micFailed", error })).toEqual({ kind: "error", error });
    });
  }

  test("a tap after a result or a retryable error records again", () => {
    const result: Phase = { kind: "result", explanation, source: "mic" };
    expect(step(result, { type: "toggle", now: 0 })).toEqual({ kind: "opening" });
    for (const error of ["blocked", "no-mic", "quiet", "engine"] as const) {
      expect(step({ kind: "error", error }, { type: "toggle", now: 0 })).toEqual({ kind: "opening" });
    }
  });

  test("a tap does nothing where recording can't work (unsupported, in-app browser)", () => {
    for (const error of ["unsupported", "in-app"] as const) {
      const p: Phase = { kind: "error", error };
      expect(step(p, { type: "toggle", now: 0 })).toBe(p);
    }
  });
});

describe("stopping", () => {
  test("a tap stops the take", () => {
    expect(step(recording(0), { type: "toggle", now: 900 })).toEqual({
      kind: "analysing",
      stage: "capturing",
      source: "mic",
      stopReason: "tap",
    });
  });

  test("the cap stops the take at exactly CAP_MS", () => {
    expect(CAP_MS).toBe(4000);
    expect(step(recording(100), { type: "tick", now: 100 + CAP_MS - 1 })).toEqual(recording(100));
    expect(step(recording(100), { type: "tick", now: 100 + CAP_MS })).toMatchObject({
      kind: "analysing",
      stopReason: "cap",
    });
  });

  test("a card's longer cap holds the take open until that cap, not CAP_MS", () => {
    const p = step({ kind: "opening" }, { type: "micReady", now: 0, capMs: 7000 });
    expect(p).toEqual(recording(0, { capMs: 7000 }));
    expect(step(p, { type: "tick", now: CAP_MS })).toBe(p);
    expect(step(p, { type: "tick", now: 6999 })).toBe(p);
    expect(step(p, { type: "tick", now: 7000 })).toMatchObject({ kind: "analysing", stopReason: "cap" });
  });

  test("a cap past MAX_CAP_MS is held to it (the recorder keeps no more)", () => {
    expect(MAX_CAP_MS).toBe(9000);
    expect(step({ kind: "opening" }, { type: "micReady", now: 0, capMs: 60_000 })).toEqual(
      recording(0, { capMs: MAX_CAP_MS }),
    );
  });

  test("a cap that makes no sense (zero, negative, not finite) falls back to CAP_MS", () => {
    for (const capMs of [0, -5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(step({ kind: "opening" }, { type: "micReady", now: 0, capMs })).toEqual(recording(0));
    }
  });

  test("a level frame past the cap also stops at the cap", () => {
    expect(step(recording(0), { type: "level", db: LOUD, now: CAP_MS + 10 })).toMatchObject({
      kind: "analysing",
      stopReason: "cap",
    });
  });

  test("silence before any speech never stops the take", () => {
    let p = recording(0);
    for (let t = 50; t < CAP_MS; t += 50) p = step(p, { type: "level", db: QUIET, now: t });
    expect(p.kind).toBe("recording");
  });

  test("speech marks the take as heard and remembers when", () => {
    const p = step(recording(0), { type: "level", db: LOUD, now: 300 });
    expect(p).toMatchObject({ kind: "recording", heardSpeech: true, lastLoudAt: 300 });
  });

  test("0.8 s of quiet after speech stops the take, not a frame sooner", () => {
    expect(SILENCE_MS).toBe(800);
    let p = step(recording(0), { type: "level", db: LOUD, now: 300 });
    p = step(p, { type: "level", db: QUIET, now: 300 + SILENCE_MS - 1 });
    expect(p.kind).toBe("recording");
    p = step(p, { type: "level", db: QUIET, now: 300 + SILENCE_MS });
    expect(p).toMatchObject({ kind: "analysing", stopReason: "silence", source: "mic" });
  });

  test("the silence clock restarts at each loud frame", () => {
    let p = step(recording(0), { type: "level", db: LOUD, now: 100 });
    p = step(p, { type: "level", db: QUIET, now: 700 });
    p = step(p, { type: "level", db: LOUD, now: 800 });
    p = step(p, { type: "level", db: QUIET, now: 1500 });
    expect(p.kind).toBe("recording");
    p = step(p, { type: "level", db: QUIET, now: 1600 });
    expect(p).toMatchObject({ kind: "analysing", stopReason: "silence" });
  });

  test("a tick also notices the silence (level frames can stall)", () => {
    const p = step(recording(0, { heardSpeech: true, lastLoudAt: 200 }), { type: "tick", now: 200 + SILENCE_MS });
    expect(p).toMatchObject({ kind: "analysing", stopReason: "silence" });
  });

  test("a speech-level frame at exactly the threshold counts as speech", () => {
    expect(step(recording(0), { type: "level", db: SPEECH_DB, now: 10 })).toMatchObject({ heardSpeech: true });
  });

  test("level frames update the meter (0 at the floor, 1 at full scale, clamped)", () => {
    expect(step(recording(0), { type: "level", db: -120, now: 10 })).toMatchObject({ level: 0 });
    expect(step(recording(0), { type: "level", db: 0, now: 10 })).toMatchObject({ level: 1 });
    expect(step(recording(0), { type: "level", db: 6, now: 10 })).toMatchObject({ level: 1 });
    const mid = step(recording(0), { type: "level", db: -30, now: 10 });
    expect(mid.kind === "recording" && mid.level > 0 && mid.level < 1).toBe(true);
  });

  test("an interruption (call, mic unplugged) drops the take", () => {
    expect(step(recording(0), { type: "interrupted" })).toEqual(idle);
  });

  test("ticks outside recording change nothing", () => {
    for (const p of [idle, { kind: "opening" } as Phase, { kind: "error", error: "quiet" } as Phase]) {
      expect(step(p, { type: "tick", now: 99999 })).toBe(p);
    }
  });
});

describe("analysing", () => {
  const capturing: Phase = { kind: "analysing", stage: "capturing", source: "mic", stopReason: "tap" };

  test("a silent take is the quiet error, never a score", () => {
    expect(step(capturing, { type: "captured", silent: true })).toEqual({ kind: "error", error: "quiet" });
  });

  test("a take with sound moves on to the engine", () => {
    expect(step(capturing, { type: "captured", silent: false })).toMatchObject({ kind: "analysing", stage: "loading" });
  });

  test("the worker's progress moves the stage", () => {
    const loading = step(capturing, { type: "captured", silent: false });
    expect(step(loading, { type: "progress", stage: "measuring" })).toMatchObject({ stage: "measuring" });
  });

  test("taps while analysing are ignored", () => {
    expect(step(capturing, { type: "toggle", now: 1 })).toBe(capturing);
  });

  test("the result ends analysing, keeping where the audio came from", () => {
    expect(step(capturing, { type: "result", explanation })).toEqual({ kind: "result", explanation, source: "mic" });
  });

  test("an engine failure is the engine error", () => {
    expect(step(capturing, { type: "failed" })).toEqual({ kind: "error", error: "engine" });
  });

  test("results and failures arriving outside analysing are ignored (stale worker replies)", () => {
    expect(step(idle, { type: "result", explanation })).toBe(idle);
    expect(step(idle, { type: "failed" })).toBe(idle);
    expect(step(idle, { type: "progress", stage: "measuring" })).toBe(idle);
    expect(step(idle, { type: "captured", silent: false })).toBe(idle);
  });
});

describe("samples", () => {
  test("a sample can run from idle, a result or any error", () => {
    const want: Phase = { kind: "analysing", stage: "loading", source: "sample", stopReason: null };
    expect(step(idle, { type: "sample" })).toEqual(want);
    expect(step({ kind: "result", explanation, source: "mic" }, { type: "sample" })).toEqual(want);
    for (const error of ["blocked", "no-mic", "unsupported", "in-app", "quiet", "engine"] as const) {
      expect(step({ kind: "error", error }, { type: "sample" })).toEqual(want);
    }
  });

  test("a sample can't start over a take or an analysis", () => {
    const r = recording(0);
    expect(step(r, { type: "sample" })).toBe(r);
    expect(step({ kind: "opening" }, { type: "sample" })).toEqual({ kind: "opening" });
  });

  test("a sample result says it came from the sample", () => {
    const p = step(idle, { type: "sample" });
    expect(step(p, { type: "result", explanation })).toMatchObject({ source: "sample" });
  });
});

describe("choosing a card", () => {
  test("goes back to idle from a result or a retryable error", () => {
    expect(step({ kind: "result", explanation, source: "mic" }, { type: "card" })).toEqual(idle);
    expect(step({ kind: "error", error: "quiet" }, { type: "card" })).toEqual(idle);
  });

  test("keeps an error that explains why recording can't work", () => {
    for (const error of ["unsupported", "in-app"] as const) {
      const p: Phase = { kind: "error", error };
      expect(step(p, { type: "card" })).toBe(p);
    }
  });

  test("is ignored during a take or an analysis", () => {
    const r = recording(0);
    expect(step(r, { type: "card" })).toBe(r);
    const a: Phase = { kind: "analysing", stage: "loading", source: "sample", stopReason: null };
    expect(step(a, { type: "card" })).toBe(a);
  });
});
