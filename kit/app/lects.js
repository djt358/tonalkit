// R143: the languages the kit records. A deck's `lect` picks the copy and consent files, the
// background questions and how a card's text is tagged. Mandarin is the default, so a deck or a
// stored session from before R143 reads as it always did.
//
// To add a language: an entry here, copy.<lect>.json, CONSENT.<lect>.md and its deck (R148). The
// switch, its order and "being checked" follow from those.
import { SPEAKER_OPTIONS, DEFAULT_SPEAKER } from "./session.js";

export const DEFAULT_LECT = "cmn";

export const LECTS = Object.freeze({
  cmn: {
    name: "Mandarin", // R148: the switch's tab, in English and in the language itself
    endonym: "中文",
    endonymLang: "zh",
    deck: "s05-v1", // the deck its tab opens
    copy: "../copy.json",
    consent: "../CONSENT.md",
    questions: SPEAKER_OPTIONS,
    speaker: DEFAULT_SPEAKER,
    faceLang: (script) => (script === "traditional" ? "zh-Hant" : "zh-Hans"),
    noteLang: (script) => (script === "traditional" ? "zh-Hant" : "zh-Hans"), // notes name characters
  },
  yor: {
    name: "Yorùbá",
    endonym: "Yorùbá",
    endonymLang: "yo",
    deck: "yor-v1",
    copy: "../copy.yor.json",
    consent: "../CONSENT.yor.md",
    // Cards always show every tone mark, so how they look is not a question: two, both declinable.
    questions: {
      background: ["native", "heritage", "learner", "prefer_not"],
      grew_up_hearing: ["nigeria", "benin_togo", "other", "prefer_not"],
    },
    speaker: { background: "prefer_not", grew_up_hearing: "prefer_not", script: "latin", reading: "tone_marks" },
    faceLang: () => "yo",
    noteLang: () => "en", // "Meaning: ..." glosses
  },
});

const rules = (lect) => LECTS[lect] ?? LECTS[DEFAULT_LECT];

/** The lect of a deck's meta; anything unknown or missing is Mandarin's. */
export const lectOf = (meta) => (Object.hasOwn(LECTS, meta?.lect) ? meta.lect : DEFAULT_LECT);

/** The lect a `?deck=` id points at (`yor-v1` -> yor), before the deck itself has loaded. */
export function lectHint(deckId) {
  const first = String(deckId ?? "").split("-", 1)[0];
  return first !== DEFAULT_LECT && Object.hasOwn(LECTS, first) ? first : DEFAULT_LECT;
}

export const deckId = (lect) => rules(lect).deck;
export const copyUrl = (lect) => rules(lect).copy;
export const consentUrl = (lect) => rules(lect).consent;
export const speakerQuestions = (lect) => rules(lect).questions;
export const defaultSpeaker = (lect) => ({ ...rules(lect).speaker });
export const faceLang = (lect, script) => rules(lect).faceLang(script);
export const noteLang = (lect, script) => rules(lect).noteLang(script);
