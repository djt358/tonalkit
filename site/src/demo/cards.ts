// The demo's cards, by language and tier. Each states its tones, and the request grades against
// exactly those (no other reading is guessed at). Tones are the spoken (surface) tones: Mandarin
// 一, 不 and the first syllable of 水果 change tone in these words, and the card asks for what a
// speaker says.
//
// Tiers: easy is one syllable, medium a word or short phrase, hard an idiom, a tongue twister or
// a sentence. Hard is where the engine is weakest today, and the page says so.
import { type LangId, type Language, languageById, shapeOf } from "./languages";
import { CAP_MS, MAX_CAP_MS } from "./state";

export type Tier = "easy" | "medium" | "hard";
export const TIERS: readonly Tier[] = ["easy", "medium", "hard"];

export interface Syllable {
  /** The syllable as written (a character, or a piece of a word). */
  text: string;
  /** Its romanisation: pinyin, Jyutping, or the syllable itself. */
  roman: string;
  /** Plain ASCII, the label the engine echoes back. */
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
  lang: LangId;
  tier: Tier;
  text: string;
  gloss: string;
  syllables: Syllable[];
  sample?: Sample;
}

const syl = (text: string, roman: string, label: string, tone: string): Syllable => ({ text, roman, label, tone });

/** A syllable written in Latin letters: its romanisation is itself. */
const lat = (text: string, label: string, tone: string): Syllable => syl(text, text, label, tone);

const card = (id: string, lang: LangId, tier: Tier, text: string, gloss: string, syllables: Syllable[]): Card => ({
  id,
  lang,
  tier,
  text,
  gloss,
  syllables,
});

/** An English focus card: the fall on syllable `focusAt`, mid before it and low after it. */
function focus(id: string, text: string, gloss: string, syllables: string[], focusAt: number): Card {
  return card(
    id,
    "eng",
    "hard",
    text,
    gloss,
    syllables.map((p, i) => lat(p, p.toLowerCase(), i < focusAt ? "mid" : i === focusAt ? "fall" : "low")),
  );
}

export const CARDS: readonly Card[] = [
  // Mandarin
  card("ma1", "cmn", "easy", "妈", "mother", [syl("妈", "mā", "ma", "1")]),
  card("ma2", "cmn", "easy", "麻", "hemp", [syl("麻", "má", "ma", "2")]),
  card("ma3", "cmn", "easy", "马", "horse", [syl("马", "mǎ", "ma", "3")]),
  card("ma4", "cmn", "easy", "骂", "to scold", [syl("骂", "mà", "ma", "4")]),
  {
    ...card("yi-bei-shui", "cmn", "medium", "一杯水", "a glass of water", [
      syl("一", "yì", "yi", "4"),
      syl("杯", "bēi", "bei", "1"),
      syl("水", "shuǐ", "shui", "3"),
    ]),
    sample: { url: "/samples/spoken-413.wav", synthetic: true },
  },
  card("shui-guo", "cmn", "medium", "水果", "fruit", [syl("水", "shuí", "shui", "2"), syl("果", "guǒ", "guo", "3")]),
  card("bu-dui", "cmn", "medium", "不对", "not right", [syl("不", "bú", "bu", "2"), syl("对", "duì", "dui", "4")]),
  card("hua-she-tian-zu", "cmn", "hard", "画蛇添足", "to draw legs on a snake (idiom: to overdo it)", [
    syl("画", "huà", "hua", "4"),
    syl("蛇", "shé", "she", "2"),
    syl("添", "tiān", "tian", "1"),
    syl("足", "zú", "zu", "2"),
  ]),
  card("si-shi-si", "cmn", "hard", "四是四，十是十", "four is four, ten is ten (tongue twister)", [
    syl("四", "sì", "si", "4"),
    syl("是", "shì", "shi", "4"),
    syl("四", "sì", "si", "4"),
    syl("十", "shí", "shi", "2"),
    syl("是", "shì", "shi", "4"),
    syl("十", "shí", "shi", "2"),
  ]),
  card("mama-ma-ma", "cmn", "hard", "妈妈骂马", "Mum scolds the horse", [
    syl("妈", "mā", "ma", "1"),
    syl("妈", "ma", "ma", "5"),
    syl("骂", "mà", "ma", "4"),
    syl("马", "mǎ", "ma", "3"),
  ]),

  // Cantonese (Jyutping)
  card("yue-si1", "yue", "easy", "詩", "poem", [syl("詩", "si1", "si", "1")]),
  card("yue-si2", "yue", "easy", "史", "history", [syl("史", "si2", "si", "2")]),
  card("yue-si3", "yue", "easy", "試", "to try", [syl("試", "si3", "si", "3")]),
  card("yue-si4", "yue", "easy", "時", "time", [syl("時", "si4", "si", "4")]),
  card("yue-si5", "yue", "easy", "市", "market", [syl("市", "si5", "si", "5")]),
  card("yue-si6", "yue", "easy", "事", "matter", [syl("事", "si6", "si", "6")]),
  card("yue-m-goi", "yue", "medium", "唔該", "please; thank you", [
    syl("唔", "m4", "m", "4"),
    syl("該", "goi1", "goi", "1"),
  ]),
  card("yue-zou-san", "yue", "medium", "早晨", "good morning", [
    syl("早", "zou2", "zou", "2"),
    syl("晨", "san4", "san", "4"),
  ]),
  card("yue-jat-bui-seoi", "yue", "medium", "一杯水", "a glass of water", [
    syl("一", "jat1", "jat", "1"),
    syl("杯", "bui1", "bui", "1"),
    syl("水", "seoi2", "seoi", "2"),
  ]),
  card("yue-maa-maa-fu-fu", "yue", "hard", "馬馬虎虎", "so-so (idiom; the two rising tones side by side)", [
    syl("馬", "maa5", "maa", "5"),
    syl("馬", "maa5", "maa", "5"),
    syl("虎", "fu2", "fu", "2"),
    syl("虎", "fu2", "fu", "2"),
  ]),
  card("yue-ngo-hai", "yue", "hard", "我係香港人", "I'm from Hong Kong", [
    syl("我", "ngo5", "ngo", "5"),
    syl("係", "hai6", "hai", "6"),
    syl("香", "hoeng1", "hoeng", "1"),
    syl("港", "gong2", "gong", "2"),
    syl("人", "jan4", "jan", "4"),
  ]),

  // Yoruba
  card("yor-ko-h", "yor", "easy", "kọ́", "to learn", [lat("kọ́", "ko", "H")]),
  card("yor-ko-m", "yor", "easy", "kọ", "to write; to sing", [lat("kọ", "ko", "M")]),
  card("yor-ko-l", "yor", "easy", "kọ̀", "to refuse", [lat("kọ̀", "ko", "L")]),
  card("yor-oko-mh", "yor", "medium", "ọkọ́", "hoe", [lat("ọ", "o", "M"), lat("kọ́", "ko", "H")]),
  card("yor-oko-mm", "yor", "medium", "ọkọ", "husband", [lat("ọ", "o", "M"), lat("kọ", "ko", "M")]),
  card("yor-oko-ml", "yor", "medium", "ọkọ̀", "vehicle, boat", [lat("ọ", "o", "M"), lat("kọ̀", "ko", "L")]),
  card("yor-e-ku-aaro", "yor", "hard", "Ẹ kú àárọ̀", "good morning (to an elder)", [
    lat("ẹ", "e", "M"),
    lat("kú", "ku", "H"),
    lat("à", "a", "L"),
    lat("á", "a", "H"),
    lat("rọ̀", "ro", "L"),
  ]),
  card("yor-okan-eji-eta", "yor", "hard", "Ọ̀kan, èjì, ẹ̀ta", "one, two, three", [
    lat("ọ̀", "o", "L"),
    lat("kan", "kan", "M"),
    lat("è", "e", "L"),
    lat("jì", "ji", "L"),
    lat("ẹ̀", "e", "L"),
    lat("ta", "ta", "M"),
  ]),

  // English intonation
  card("eng-yes-fall", "eng", "easy", "Yes.", "a statement: falling", [lat("yes", "yes", "fall")]),
  card("eng-yes-rise", "eng", "easy", "Yes?", "a question: rising", [lat("yes", "yes", "rise")]),
  card("eng-no-fall", "eng", "easy", "No.", "a statement: falling", [lat("no", "no", "fall")]),
  card("eng-no-rise", "eng", "easy", "No?", "a question: rising", [lat("no", "no", "rise")]),
  card("eng-okay-fall", "eng", "medium", "Okay.", "agreeing", [lat("o", "o", "mid"), lat("kay", "kay", "fall")]),
  card("eng-okay-rise", "eng", "medium", "Okay?", "checking", [lat("o", "o", "mid"), lat("kay", "kay", "rise")]),
  card("eng-really", "eng", "medium", "Really?", "surprise: a low start, then a rise", [
    lat("rea", "rea", "low"),
    lat("lly", "lly", "rise"),
  ]),
  focus(
    "eng-focus-she",
    "I never said SHE stole my money.",
    "someone did, just not her",
    ["I", "nev", "er", "said", "SHE", "stole", "my", "mon", "ey"],
    4,
  ),
  focus(
    "eng-focus-stole",
    "I never said she STOLE my money.",
    "she did something else with it",
    ["I", "nev", "er", "said", "she", "STOLE", "my", "mon", "ey"],
    5,
  ),
  card("eng-leaving", "eng", "hard", "You're leaving tomorrow?", "a question: low on the focus, then a rise", [
    lat("you're", "you're", "mid"),
    lat("lea", "lea", "mid"),
    lat("ving", "ving", "mid"),
    lat("to", "to", "mid"),
    lat("mor", "mor", "low"),
    lat("row", "row", "rise"),
  ]),
];

/**
 * The card the page opens on: three syllables, so the register comes from more than one, and it
 * has the sample. (A lone tone 1 grades worst from a cold start: one level syllable is its own
 * register.)
 */
export const DEFAULT_CARD = CARDS.find((c) => c.id === "yi-bei-shui") as Card;

export const cardById = (id: string): Card | undefined => CARDS.find((c) => c.id === id);

export const cardsFor = (lang: LangId, tier: Tier): Card[] => CARDS.filter((c) => c.lang === lang && c.tier === tier);

/** The first card of a language at a tier. Every language has cards at every tier (tested). */
export const firstCard = (lang: LangId, tier: Tier): Card => cardsFor(lang, tier)[0] as Card;

/** The shape syllable `i` of a card draws: its tone, in its place, after the tone before it. */
export function syllableShape(c: Card, i: number): number[] {
  const s = c.syllables[i];
  if (!s) throw new RangeError(`${c.id} has no syllable ${i}`);
  return shapeOf(languageById(c.lang), s.tone, {
    final: i === c.syllables.length - 1,
    prev: c.syllables[i - 1]?.tone ?? null,
  });
}

/** The recording cap for a card: 4 s up to three syllables, then 700 ms more for each. */
export function capFor(c: Card): number {
  return Math.min(MAX_CAP_MS, CAP_MS + 700 * Math.max(0, c.syllables.length - 3));
}

/** Whether a language writes a romanisation apart from its text (pinyin, Jyutping). */
export const romanised = (l: Language): boolean => l.textLang !== l.romanLang;

/**
 * The line under a card's text: its romanisation (yì bēi shuǐ), or, for a language written in
 * Latin letters, its syllables split with dots so the syllable count shows (o·kay).
 */
export function romanLine(c: Card): string {
  return romanised(languageById(c.lang))
    ? c.syllables.map((s) => s.roman).join(" ")
    : c.syllables.map((s) => s.roman).join("·");
}

/** A card button's second line: the romanisation where there is one, else the gloss. */
export function optionSub(c: Card): string {
  return romanised(languageById(c.lang)) ? romanLine(c) : c.gloss;
}

/** What the status line asks for while recording: "一杯水 (yì bēi shuǐ)", or "Okay?". */
export function sayLine(c: Card): string {
  return romanised(languageById(c.lang)) ? `${c.text} (${romanLine(c)})` : c.text;
}
