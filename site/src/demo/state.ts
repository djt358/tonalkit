// The demo's state machine: idle, opening the microphone, recording, analysing, result, error.
// Pure: the page feeds it events (taps, level frames, clock ticks, worker replies) and acts on
// the phase it returns.
import type { Explanation } from "../engine/types";

/** The demo's cap on a take of up to three syllables (the engine's is 30 s). */
export const CAP_MS = 4000;
/** The longest cap any card gets (cards.ts capFor): the recorder keeps this much. */
export const MAX_CAP_MS = 9000;
/** This much quiet after speech ends the take. */
export const SILENCE_MS = 800;
/** A 50 ms level frame at or above this (dBFS RMS) counts as speech. */
export const SPEECH_DB = -45;
/** The level meter's floor: at or below this it reads empty. */
export const METER_FLOOR_DB = -60;

export type ErrorKind = "blocked" | "no-mic" | "unsupported" | "in-app" | "quiet" | "engine";
export type Stage = "capturing" | "loading" | "measuring";
export type Source = "mic" | "sample";
export type StopReason = "tap" | "cap" | "silence";

export type Phase =
  | { kind: "idle" }
  | { kind: "opening" }
  | {
      kind: "recording";
      startedAt: number;
      /** This take's cap: the card's (capFor), CAP_MS unless the micReady event says otherwise. */
      capMs: number;
      heardSpeech: boolean;
      lastLoudAt: number | null;
      level: number;
    }
  | { kind: "analysing"; stage: Stage; source: Source; stopReason: StopReason | null }
  | { kind: "result"; explanation: Explanation; source: Source }
  | { kind: "error"; error: ErrorKind };

export type Event =
  | { type: "toggle"; now: number }
  | { type: "micReady"; now: number; capMs?: number }
  | { type: "micFailed"; error: "blocked" | "no-mic" | "unsupported" }
  | { type: "level"; db: number; now: number }
  | { type: "tick"; now: number }
  | { type: "interrupted" }
  | { type: "captured"; silent: boolean }
  | { type: "progress"; stage: Exclude<Stage, "capturing"> }
  | { type: "result"; explanation: Explanation }
  | { type: "failed" }
  | { type: "sample" }
  | { type: "card" };

/** Errors that say recording can't work here: taps don't retry, a card change keeps them. */
const STICKY: ReadonlySet<ErrorKind> = new Set(["unsupported", "in-app"]);

const stopped = (stopReason: StopReason): Phase => ({
  kind: "analysing",
  stage: "capturing",
  source: "mic",
  stopReason,
});

function meter(db: number): number {
  return Math.min(1, Math.max(0, (db - METER_FLOOR_DB) / -METER_FLOOR_DB));
}

/** A take's cap: the asked-for one, at most MAX_CAP_MS; CAP_MS when none, or none that makes sense. */
function capOf(asked: number | undefined): number {
  if (asked === undefined || !Number.isFinite(asked) || asked <= 0) return CAP_MS;
  return Math.min(MAX_CAP_MS, asked);
}

/** Whether a recording should stop at `now`, and why. */
function stopAt(p: Extract<Phase, { kind: "recording" }>, now: number): StopReason | null {
  if (now - p.startedAt >= p.capMs) return "cap";
  if (p.heardSpeech && p.lastLoudAt !== null && now - p.lastLoudAt >= SILENCE_MS) return "silence";
  return null;
}

export function step(p: Phase, e: Event): Phase {
  switch (p.kind) {
    case "idle":
    case "result":
    case "error": {
      const sticky = p.kind === "error" && STICKY.has(p.error);
      if (e.type === "toggle") return sticky ? p : { kind: "opening" };
      if (e.type === "sample") return { kind: "analysing", stage: "loading", source: "sample", stopReason: null };
      if (e.type === "card") return sticky || p.kind === "idle" ? p : { kind: "idle" };
      return p;
    }
    case "opening":
      if (e.type === "micReady")
        return {
          kind: "recording",
          startedAt: e.now,
          capMs: capOf(e.capMs),
          heardSpeech: false,
          lastLoudAt: null,
          level: 0,
        };
      if (e.type === "micFailed") return { kind: "error", error: e.error };
      return p;
    case "recording": {
      if (e.type === "toggle") return stopped("tap");
      if (e.type === "interrupted") return { kind: "idle" };
      if (e.type === "tick") {
        const why = stopAt(p, e.now);
        return why ? stopped(why) : p;
      }
      if (e.type === "level") {
        const loud = e.db >= SPEECH_DB;
        const next = {
          ...p,
          level: meter(e.db),
          heardSpeech: p.heardSpeech || loud,
          lastLoudAt: loud ? e.now : p.lastLoudAt,
        };
        const why = stopAt(next, e.now);
        return why ? stopped(why) : next;
      }
      return p;
    }
    case "analysing":
      if (e.type === "captured" && p.stage === "capturing") {
        return e.silent ? { kind: "error", error: "quiet" } : { ...p, stage: "loading" };
      }
      if (e.type === "progress") return { ...p, stage: e.stage };
      if (e.type === "result") return { kind: "result", explanation: e.explanation, source: p.source };
      if (e.type === "failed") return { kind: "error", error: "engine" };
      return p;
  }
}
