// Push to talk for the record button and Space. A press starts (or stops) a take, as a tap
// always has. Releasing after a hold stops the take the press started; releasing after a short
// tap leaves it running, to stop on its own when the speaker pauses. Pure: the page passes in
// the phase and the clock, and dispatches a toggle when told to.
import type { Phase } from "./state";

/** A press held at least this long is push to talk; shorter is a tap. */
export const HOLD_MS = 300;

/** The press being held: when it began, and whether it started the current take. */
export interface Held {
  since: number;
  started: boolean;
}

export interface Answer {
  held: Held | null;
  /** Dispatch a toggle to the state machine. */
  toggle: boolean;
}

export function press(held: Held | null, kind: Phase["kind"], now: number): Answer {
  if (held) return { held, toggle: false };
  switch (kind) {
    case "idle":
    case "result":
    case "error":
      return { held: { since: now, started: true }, toggle: true };
    case "recording":
      return { held: { since: now, started: false }, toggle: true };
    case "opening":
    case "analysing":
      return { held: { since: now, started: false }, toggle: false };
  }
}

export function release(held: Held | null, kind: Phase["kind"], now: number): Answer {
  const toggle = held?.started === true && kind === "recording" && now - held.since >= HOLD_MS;
  return { held: null, toggle };
}
