// Advice under each syllable: one short instruction per shape delta the engine reports.
import type { Delta, DeltaKind } from "../engine/types";

const ADVICE: Record<DeltaKind, string> = {
  StartHigher: "Start higher",
  StartLower: "Start lower",
  EndHigher: "End higher",
  EndLower: "End lower",
  TurnEarlier: "Turn earlier",
  TurnLater: "Turn later",
  WiderRange: "Use more of your range",
  NarrowerRange: "Keep it tighter",
};

export const MAX_ADVICE = 2;

export function adviceFor(delta: Delta): string {
  const text = ADVICE[delta.kind];
  if (text === undefined) throw new Error(`no advice for delta kind ${String(delta.kind)}`);
  return text;
}

/** At most two lines, largest amount first (stable on ties), each kind once. */
export function topAdvice(deltas: readonly Delta[]): string[] {
  const ranked = deltas.map((d, i) => ({ d, i })).sort((a, b) => b.d.amount - a.d.amount || a.i - b.i);
  const lines: string[] = [];
  for (const { d } of ranked) {
    const text = adviceFor(d);
    if (!lines.includes(text)) lines.push(text);
    if (lines.length === MAX_ADVICE) break;
  }
  return lines;
}
