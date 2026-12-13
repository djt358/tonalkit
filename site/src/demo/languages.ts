// The demo's languages: each names its pack (packs/<id>/<id>.toml), the accent it grades in, how
// its tones are spoken of, and the shape a tone's glyph draws. Shapes are the pack's citation
// contours, plus the contextual forms the pack weights most where a card needs one; the tests
// check them against the packs.

export type LangId = "cmn" | "yue" | "yor" | "eng";

export interface ToneInfo {
  /** Plain words for the shape. */
  name: string;
}

export interface Context {
  /** The last syllable of the card. */
  final: boolean;
  /** The tone of the syllable before, if any. */
  prev: string | null;
}

export interface Language {
  id: LangId;
  /** The tab's label. */
  name: string;
  /** BCP 47 tag of the card's text. */
  textLang: string;
  /** BCP 47 tag of the romanisation under it. */
  romanLang: string;
  /** The accent the pack grades in (its base accent). */
  accent: string;
  /** Whether tones are spoken of by number ("Tone 3") or by name ("High tone"). */
  numbered: boolean;
  tones: Readonly<Record<string, ToneInfo>>;
  /** One line under the tabs: what the language shows, and how far along its pack is. */
  note: string;
  /** Chao knots for a tone in context; throws for a tone the language lacks. */
  shape: (tone: string, ctx: Context) => number[];
}

function citation(knots: Readonly<Record<string, number[]>>, lang: string) {
  return (tone: string): number[] => {
    const k = knots[tone];
    if (!k) throw new RangeError(`${lang}: no shape for tone ${tone}`);
    return [...k];
  };
}

const CMN_CITATION = citation({ "1": [5, 5], "2": [3, 5], "3": [2, 1, 4], "4": [5, 1] }, "cmn");
/** The light tone's height after each tone (the pack's t5-after rules), drawn level. */
const CMN_LIGHT: Readonly<Record<string, number>> = { "1": 2, "2": 3, "3": 4, "4": 1 };

const YUE_CITATION = citation({ "1": [5, 5], "2": [2, 5], "3": [3, 3], "4": [2, 1], "5": [2, 3], "6": [2, 2] }, "yue");
const YOR_CITATION = citation({ H: [4, 4], M: [3, 3], L: [2, 2] }, "yor");
const ENG_CITATION = citation({ fall: [5, 1], rise: [2, 5], high: [4, 4], mid: [3, 3], low: [1, 1] }, "eng");

export const LANGUAGES: readonly Language[] = [
  {
    id: "cmn",
    name: "Mandarin",
    textLang: "zh-Hans",
    romanLang: "zh-Latn-pinyin",
    accent: "cmn-standard",
    numbered: true,
    tones: {
      "1": { name: "high and level" },
      "2": { name: "rising" },
      "3": { name: "low, dipping" },
      "4": { name: "falling" },
      "5": { name: "light" },
    },
    note: "Four tones and a light one.",
    shape: (tone, { final, prev }) => {
      if (tone === "3" && !final) return [2, 1];
      if (tone === "5") {
        const h = (prev && CMN_LIGHT[prev]) || 3;
        return [h, h];
      }
      return CMN_CITATION(tone);
    },
  },
  {
    id: "yue",
    name: "Cantonese",
    textLang: "yue-Hant-HK",
    romanLang: "yue-Latn-jyutping",
    accent: "yue-HK",
    numbered: true,
    tones: {
      "1": { name: "high level" },
      "2": { name: "high rising" },
      "3": { name: "mid level" },
      "4": { name: "low falling" },
      "5": { name: "low rising" },
      "6": { name: "low level" },
    },
    note: "Six tones; three are level and differ only in height. New, untested on real voices.",
    shape: (tone) => YUE_CITATION(tone),
  },
  {
    id: "yor",
    name: "Yorùbá",
    textLang: "yo",
    romanLang: "yo",
    accent: "yor-standard",
    numbered: false,
    tones: { H: { name: "High tone" }, M: { name: "Mid tone" }, L: { name: "Low tone" } },
    note: "Three level tones: á high, a mid, à low. New, untested on real voices.",
    shape: (tone, { final, prev }) => {
      if (tone === "L" && final) return [2, 1];
      if (tone === "H" && prev === "L") return [2, 4];
      return YOR_CITATION(tone);
    },
  },
  {
    id: "eng",
    name: "English",
    textLang: "en",
    romanLang: "en",
    accent: "eng-general",
    numbered: false,
    tones: {
      fall: { name: "Falling, as in a statement" },
      rise: { name: "Rising, as in a question" },
      high: { name: "High" },
      mid: { name: "Mid" },
      low: { name: "Low, after the focus" },
    },
    note: "Intonation, not tones: pitch makes a question and moves the focus. Experimental.",
    shape: (tone) => ENG_CITATION(tone),
  },
];

export function languageById(id: LangId): Language {
  const l = LANGUAGES.find((x) => x.id === id);
  if (!l) throw new RangeError(`no language ${id}`);
  return l;
}

export function shapeOf(lang: Language, tone: string, ctx: Context): number[] {
  return lang.shape(tone, ctx);
}

/** How a chip or glyph names a tone: "Tone 3, low, dipping", or "High tone". */
export function toneText(lang: Language, tone: string): string {
  const info = lang.tones[tone];
  if (lang.numbered) return `Tone ${tone}${info ? `, ${info.name}` : ""}`;
  return info?.name ?? tone;
}

/** How a chip says what it heard: "Heard tone 3", or "Heard: high tone". */
export function heardText(lang: Language, tone: string): string {
  if (lang.numbered) return `Heard tone ${tone}`;
  const name = lang.tones[tone]?.name ?? tone;
  return `Heard: ${name.charAt(0).toLowerCase()}${name.slice(1)}`;
}
