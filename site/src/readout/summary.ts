// What each result chip says, and the sentence the live region reads. Pure.
import type { Card, Syllable } from "../demo/cards";
import { TONE_NAMES } from "../demo/cards";
import { COPY } from "../demo/copy";
import type { ExplainedSyllable, Explanation } from "../engine/types";
import { adviceFor, adviceIcon, shownDeltas } from "./advice";

export const CLOSE = 0.7;
export const PARTIAL = 0.4;

export function matchLabel(p: number): string {
  return band(p, COPY.match);
}

/** The meter's word when no one tone was heard: it then rates how near the shape is, no more. */
export function shapeLabel(p: number): string {
  return band(p, COPY.shape);
}

function band(p: number, words: { close: string; partial: string; weak: string }): string {
  if (p >= CLOSE) return words.close;
  if (p >= PARTIAL) return words.partial;
  return words.weak;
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

/**
 * One chip. `syllables` is how many the take has: a one-syllable take gets no level advice
 * (see shownDeltas). A syllable with no clear tone keeps its meter, worded as the shape's.
 */
export function describeSyllable(s: ExplainedSyllable, card: Syllable | undefined, syllables: number): SyllableView {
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
    match:
      s.p_correct === null
        ? null
        : { p: s.p_correct, label: s.heard === null ? shapeLabel(s.p_correct) : matchLabel(s.p_correct) },
    advice: shownDeltas(s.deltas, syllables).map((d) => ({ text: adviceFor(d), icon: adviceIcon(d.kind) })),
    measured: true,
  };
}

export function announce(e: Explanation, card: Card): string {
  const parts = e.syllables.map((s, i) => {
    const v = describeSyllable(s, card.syllables[i], e.syllables.length);
    const lines = [v.target, v.heard, ...(v.match ? [v.match.label] : []), ...v.advice.map((a) => a.text)];
    return `${v.pinyin}: ${lines.map((l) => l.replace(/\.$/, "")).join(". ")}.`;
  });
  return [`Result for ${card.hanzi}.`, ...parts].join(" ");
}
