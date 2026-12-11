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

/** The deltas worth saying: at most two, largest amount first (stable on ties), each kind once. */
export function topDeltas(deltas: readonly Delta[]): Delta[] {
  const ranked = deltas.map((d, i) => ({ d, i })).sort((a, b) => b.d.amount - a.d.amount || a.i - b.i);
  const out: Delta[] = [];
  for (const { d } of ranked) {
    if (!out.some((o) => o.kind === d.kind)) out.push(d);
    if (out.length === MAX_ADVICE) break;
  }
  return out;
}

export function topAdvice(deltas: readonly Delta[]): string[] {
  return topDeltas(deltas).map(adviceFor);
}

const ICONS: Record<DeltaKind, string> = {
  StartHigher: "↑",
  EndHigher: "↑",
  StartLower: "↓",
  EndLower: "↓",
  TurnEarlier: "←",
  TurnLater: "→",
  WiderRange: "↕",
  NarrowerRange: "→←",
};

/** A small direction mark beside the advice (decorative: the text says it). */
export function adviceIcon(kind: DeltaKind): string {
  return ICONS[kind];
}
