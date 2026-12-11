// What each result chip says, and the sentence the live region reads. Pure.
import type { Card, Syllable } from "../demo/cards";
import { TONE_NAMES } from "../demo/cards";
import { COPY } from "../demo/copy";
import type { ExplainedSyllable, Explanation } from "../engine/types";
import { adviceFor, adviceIcon, topDeltas } from "./advice";

export const CLOSE = 0.7;
export const PARTIAL = 0.4;

export function matchLabel(p: number): string {
  if (p >= CLOSE) return COPY.match.close;
  if (p >= PARTIAL) return COPY.match.partial;
  return COPY.match.weak;
}

export interface SyllableView {
  text: string;
  pinyin: string;
  target: string;
  heard: string;
  match: { p: number; label: string } | null;
  advice: { text: string; icon: string }[];
  measured: boolean;
}

const toneText = (tone: string) => `Tone ${tone}${TONE_NAMES[tone] ? `, ${TONE_NAMES[tone]}` : ""}`;

export function describeSyllable(s: ExplainedSyllable, card: Syllable | undefined): SyllableView {
  const base = {
    text: card?.hanzi ?? "",
    pinyin: card?.pinyin ?? s.label ?? "",
    target: toneText(s.expected),
  };
  if (s.status === "not_measured")
    return { ...base, heard: COPY.notMeasured, match: null, advice: [], measured: false };
  return {
    ...base,
    heard: s.heard === null ? COPY.unclear : `Heard tone ${s.heard}`,
    match: s.heard === null || s.p_correct === null ? null : { p: s.p_correct, label: matchLabel(s.p_correct) },
    advice: topDeltas(s.deltas).map((d) => ({ text: adviceFor(d), icon: adviceIcon(d.kind) })),
    measured: true,
  };
}

export function announce(e: Explanation, card: Card): string {
  const parts = e.syllables.map((s, i) => {
    const v = describeSyllable(s, card.syllables[i]);
    const lines = [v.target, v.heard, ...(v.match ? [v.match.label] : []), ...v.advice.map((a) => a.text)];
    return `${v.pinyin}: ${lines.map((l) => l.replace(/\.$/, "")).join(". ")}.`;
  });
  return [`Result for ${card.hanzi}.`, ...parts].join(" ");
}
