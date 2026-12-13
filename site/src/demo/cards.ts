// The demo's cards. Each states its tones, and the request grades against exactly those
// (no other reading is guessed at). Tones are the spoken (surface) tones: 一, 不 and the first
// syllable of 水果 change tone in these words, and the card asks for what a speaker says.

export interface Syllable {
  hanzi: string;
  pinyin: string;
  /** Plain ASCII pinyin, the label the engine echoes back. */
  label: string;
  tone: string;
}

export interface Sample {
  url: string;
  /** Made by a speech synthesiser, not a person: the page says so. */
  synthetic: boolean;
}

export interface Card {
  id: string;
  hanzi: string;
  gloss: string;
  syllables: Syllable[];
  sample?: Sample;
}

const syl = (hanzi: string, pinyin: string, label: string, tone: string): Syllable => ({ hanzi, pinyin, label, tone });

export const CARDS: readonly Card[] = [
  { id: "ma1", hanzi: "妈", gloss: "mother", syllables: [syl("妈", "mā", "ma", "1")] },
  { id: "ma2", hanzi: "麻", gloss: "hemp", syllables: [syl("麻", "má", "ma", "2")] },
  { id: "ma3", hanzi: "马", gloss: "horse", syllables: [syl("马", "mǎ", "ma", "3")] },
  { id: "ma4", hanzi: "骂", gloss: "to scold", syllables: [syl("骂", "mà", "ma", "4")] },
  {
    id: "yi-bei-shui",
    hanzi: "一杯水",
    gloss: "a glass of water",
    syllables: [syl("一", "yì", "yi", "4"), syl("杯", "bēi", "bei", "1"), syl("水", "shuǐ", "shui", "3")],
    sample: { url: "/samples/spoken-413.wav", synthetic: true },
  },
  {
    id: "shui-guo",
    hanzi: "水果",
    gloss: "fruit",
    syllables: [syl("水", "shuí", "shui", "2"), syl("果", "guǒ", "guo", "3")],
  },
  {
    id: "bu-dui",
    hanzi: "不对",
    gloss: "not right",
    syllables: [syl("不", "bú", "bu", "2"), syl("对", "duì", "dui", "4")],
  },
];

/**
 * The card the page opens on: three syllables, so the register comes from more than one, and it
 * has the sample. (A lone tone 1 grades worst from a cold start: one level syllable is its own
 * register.)
 */
export const DEFAULT_CARD = CARDS.find((c) => c.id === "yi-bei-shui") as Card;

export const cardById = (id: string): Card | undefined => CARDS.find((c) => c.id === id);

export const TONE_NAMES: Readonly<Record<string, string>> = {
  "1": "high and level",
  "2": "rising",
  "3": "low, dipping",
  "4": "falling",
  "5": "light",
};

/**
 * The shape a card's glyph draws, in Chao numbers: the pack's citation contours, with a
 * non-final tone 3 as the half-third (low, falling) the standard accent weights most.
 */
export function glyphShape(tone: string, final: boolean): number[] {
  switch (tone) {
    case "1":
      return [5, 5];
    case "2":
      return [3, 5];
    case "3":
      return final ? [2, 1, 4] : [2, 1];
    case "4":
      return [5, 1];
    default:
      throw new RangeError(`no glyph for tone ${tone}`);
  }
}
