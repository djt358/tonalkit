// Every line the demo shows, in one place. Plain words, no jargon, no dashes as punctuation.
import type { Tier } from "./cards";
import type { ErrorKind, Stage } from "./state";

export const COPY = {
  badge: "Research preview: scores use unfitted starting values.",
  privacy: "Your voice never leaves this device. No accounts, no analytics, no cookies.",
  notMeasured: "Couldn't hear a clear tone here. Try again a little louder or closer.",
  aim: "Aim for this shape",
  language: "Language",
  level: "Level",
  tiers: { easy: "Easy", medium: "Medium", hard: "Hard" } satisfies Record<Tier, string>,
  /** After the language's note on the hard tier: we show where the engine is weakest. */
  hardNote: "Hard is where the engine is weakest today: expect misses. That's the work left, shown as it is.",
  hint: "Hold Record or Space while you speak, or tap once and it stops when you pause.",
  /** Touch screens: a tap starts a take (holding is for a mouse or Space). */
  hintTouch: "Tap Record, then say the word. It stops when you pause.",
  record: "Record",
  recordAgain: "Record again",
  stop: "Stop",
  /** While Record or Space is held down (push to talk). */
  release: "Release to stop",
  opening: "Waiting for the microphone",
  listening: "Listening",
  sample: "Try a sample",
  sampleNote: "Synthetic voice",
  sampleCaption: "A synthetic voice saying this card.",
  stages: {
    capturing: "Finishing the recording",
    loading: "Loading the model",
    measuring: "Measuring your tones",
  } satisfies Record<Stage, string>,
  errors: {
    blocked: "Microphone access is off for this site. Allow it in your browser settings, or try a sample.",
    "no-mic": "Couldn't use a microphone. Check one is connected and free, or try a sample.",
    unsupported: "This browser can't record here. Try a recent Safari, Chrome or Firefox, or try a sample.",
    "in-app": "This app's built-in browser can't record. Open the page in Safari or Chrome, or try a sample.",
    quiet: "Couldn't hear anything. Try again a little louder or closer, or try a sample.",
    engine: "Something went wrong measuring that. Try again, or try a sample.",
  } satisfies Record<ErrorKind, string>,
  legend: { target: "Target shape", you: "Your tone", pitch: "Your pitch" },
  scaleHigh: "High",
  scaleLow: "Low",
  match: { close: "Close match", partial: "Partial match", weak: "Weak match" },
  /** When no one tone stood out: the meter then rates the shape alone, so it says so. */
  unclear: "Not clearly one tone",
  shape: { close: "Shape: close", partial: "Shape: fair", weak: "Shape: off" },
} as const;
