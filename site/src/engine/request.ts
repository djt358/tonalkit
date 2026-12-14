// The AssessRequest JSON the engine's `explain` takes, built from a card: its language's base
// accent, the card's tones as the intended reading, nothing else to compare against.
import type { Card } from "../demo/cards";
import { languageById } from "../demo/languages";

export interface ToneTarget {
  tone: string;
  lexical_variants: never[];
  label: string;
}

export interface Request {
  grading: { accent: string; style: null; style_weight: number };
  intended: { id: string; targets: ToneTarget[] };
  distractors: never[];
  external: never[];
  compare_accents: never[];
}

export function buildRequest(card: Card): Request {
  return {
    grading: { accent: languageById(card.lang).accent, style: null, style_weight: 0.0 },
    intended: {
      id: "intended",
      targets: card.syllables.map((s) => ({ tone: s.tone, lexical_variants: [], label: s.label })),
    },
    distractors: [],
    external: [],
    compare_accents: [],
  };
}
