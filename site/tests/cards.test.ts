import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  CARDS,
  type Card,
  capFor,
  cardById,
  cardsFor,
  DEFAULT_CARD,
  firstCard,
  optionSub,
  romanLine,
  sayLine,
  syllableShape,
  TIERS,
} from "../src/demo/cards";
import { LANGUAGES, type LangId, languageById, shapeOf, toneText } from "../src/demo/languages";
import { CAP_MS, MAX_CAP_MS } from "../src/demo/state";
import { buildRequest } from "../src/engine/request";

const pack = (lang: LangId) => readFileSync(join(import.meta.dir, `../../packs/${lang}/${lang}.toml`), "utf8");

/** Each `[[tone]]` of a pack: its id and citation `chao = [...]` (or "context"). */
function tones(lang: LangId): Record<string, number[] | "context"> {
  const out: Record<string, number[] | "context"> = {};
  for (const m of pack(lang).matchAll(
    /\[\[tone\]\]\s*\nid = "([^"]+)"\s*\nname = [^\n]*\nchao = (\[[^\]]*\]|"context")/g,
  )) {
    const chao = m[2] as string;
    out[m[1] as string] = chao === '"context"' ? "context" : chao.slice(1, -1).split(",").map(Number);
  }
  return out;
}

/** The base accent a pack declares. */
const baseAccent = (lang: LangId) => /base_accent = "([^"]+)"/.exec(pack(lang))?.[1];

/** Letters only, lower-cased: what a card's text and its syllables must agree on. */
const letters = (s: string) =>
  s
    .normalize("NFC")
    .replace(/[^\p{L}\p{M}]/gu, "")
    .toLowerCase();

const show = (c: Card) => [c.text, c.syllables.map((s) => s.roman).join(" "), c.syllables.map((s) => s.tone).join(" ")];

describe("languages", () => {
  test("are Mandarin, Cantonese, Yoruba and English, in that order", () => {
    expect(LANGUAGES.map((l) => l.id)).toEqual(["cmn", "yue", "yor", "eng"]);
    expect(LANGUAGES.map((l) => l.name)).toEqual(["Mandarin", "Cantonese", "Yorùbá", "English"]);
  });

  test("each grades against its pack's base accent", () => {
    for (const l of LANGUAGES) expect(l.accent).toBe(baseAccent(l.id) as string);
  });

  test("each names every tone of its pack, and only those", () => {
    for (const l of LANGUAGES) expect(Object.keys(l.tones).sort()).toEqual(Object.keys(tones(l.id)).sort());
  });

  test("each draws a citation tone as the pack's citation, at the end of a phrase or before it", () => {
    for (const l of LANGUAGES) {
      for (const [id, chao] of Object.entries(tones(l.id))) {
        if (chao === "context") continue;
        const drawn = [false, true].map((final) => shapeOf(l, id, { final, prev: null }));
        expect([l.id, id, drawn.some((d) => JSON.stringify(d) === JSON.stringify(chao))]).toEqual([l.id, id, true]);
      }
    }
  });

  test("Mandarin: a non-final 3 is the half-third, a final one the full dip", () => {
    const cmn = languageById("cmn");
    expect(pack("cmn")).toContain("mixture = [ { chao = [2, 1], weight = 0.75 }");
    expect(shapeOf(cmn, "3", { final: false, prev: null })).toEqual([2, 1]);
    expect(shapeOf(cmn, "3", { final: true, prev: null })).toEqual([2, 1, 4]);
  });

  test("Mandarin: the light tone 5 takes the pack's height after each tone", () => {
    const cmn = languageById("cmn");
    const after = (prev: string | null) => shapeOf(cmn, "5", { final: true, prev });
    expect([after("1"), after("2"), after("3"), after("4"), after(null)]).toEqual([
      [2, 2],
      [3, 3],
      [4, 4],
      [1, 1],
      [3, 3],
    ]);
    // The pack's own t5-after rules: one knot each, drawn level.
    for (const [prev, chao] of [
      ["1", 2],
      ["2", 3],
      ["3", 4],
      ["4", 1],
    ])
      expect(pack("cmn")).toMatch(new RegExp(`label = "t5-after-${prev}"\\s*\\nwhen = [^\\n]*\\nchao = \\[${chao}\\]`));
  });

  test("Yoruba: a low tone before a pause falls, as the pack's l-final rule weights most", () => {
    const yor = languageById("yor");
    expect(pack("yor")).toContain("mixture = [ { chao = [2, 1], weight = 0.7 }");
    expect(shapeOf(yor, "L", { final: true, prev: null })).toEqual([2, 1]);
    expect(shapeOf(yor, "L", { final: false, prev: null })).toEqual([2, 2]);
  });

  test("Yoruba: a high after a low rises, as the pack's h-after-l rule weights most", () => {
    const yor = languageById("yor");
    expect(pack("yor")).toContain("mixture = [ { chao = [2, 4], weight = 0.6 }");
    expect(shapeOf(yor, "H", { final: false, prev: "L" })).toEqual([2, 4]);
    expect(shapeOf(yor, "H", { final: false, prev: "M" })).toEqual([4, 4]);
  });

  test("an unknown tone throws", () => {
    for (const l of LANGUAGES) expect(() => shapeOf(l, "9", { final: true, prev: null })).toThrow();
  });

  test("tone text: numbered tones say their number, named ones their name", () => {
    expect(toneText(languageById("cmn"), "1")).toBe("Tone 1, high and level");
    expect(toneText(languageById("yue"), "5")).toBe("Tone 5, low rising");
    expect(toneText(languageById("yor"), "H")).toBe("High tone");
    expect(toneText(languageById("eng"), "rise")).toBe("Rising, as in a question");
    expect(toneText(languageById("cmn"), "9")).toBe("Tone 9");
  });

  test("every language marks its text and romanisation with BCP 47 tags", () => {
    for (const l of LANGUAGES) {
      expect(l.textLang).toMatch(/^[a-z]{2,3}(-[A-Za-z0-9]+)*$/);
      expect(l.romanLang).toMatch(/^[a-z]{2,3}(-[A-Za-z0-9]+)*$/);
    }
  });

  test("languageById throws for an unknown id", () => {
    expect(() => languageById("xx" as LangId)).toThrow();
  });
});

describe("cards", () => {
  test("Mandarin: the original seven, plus a hard tier of an idiom, a tongue twister and a sentence", () => {
    expect(CARDS.filter((c) => c.lang === "cmn").map((c) => [c.tier, ...show(c)])).toEqual([
      ["easy", "妈", "mā", "1"],
      ["easy", "麻", "má", "2"],
      ["easy", "马", "mǎ", "3"],
      ["easy", "骂", "mà", "4"],
      ["medium", "一杯水", "yì bēi shuǐ", "4 1 3"],
      ["medium", "水果", "shuí guǒ", "2 3"],
      ["medium", "不对", "bú duì", "2 4"],
      ["hard", "画蛇添足", "huà shé tiān zú", "4 2 1 2"],
      ["hard", "四是四，十是十", "sì shì sì shí shì shí", "4 4 4 2 4 2"],
      ["hard", "妈妈骂马", "mā ma mà mǎ", "1 5 4 3"],
    ]);
  });

  test("Cantonese: all six tones on si, then phrases, then an idiom and a sentence", () => {
    expect(CARDS.filter((c) => c.lang === "yue").map((c) => [c.tier, ...show(c)])).toEqual([
      ["easy", "詩", "si1", "1"],
      ["easy", "史", "si2", "2"],
      ["easy", "試", "si3", "3"],
      ["easy", "時", "si4", "4"],
      ["easy", "市", "si5", "5"],
      ["easy", "事", "si6", "6"],
      ["medium", "唔該", "m4 goi1", "4 1"],
      ["medium", "早晨", "zou2 san4", "2 4"],
      ["medium", "一杯水", "jat1 bui1 seoi2", "1 1 2"],
      ["hard", "馬馬虎虎", "maa5 maa5 fu2 fu2", "5 5 2 2"],
      ["hard", "我係香港人", "ngo5 hai6 hoeng1 gong2 jan4", "5 6 1 2 4"],
    ]);
  });

  test("Yoruba: kọ́ kọ kọ̀, then ọkọ́ ọkọ ọkọ̀, then a greeting and counting", () => {
    expect(CARDS.filter((c) => c.lang === "yor").map((c) => [c.tier, ...show(c)])).toEqual([
      ["easy", "kọ́", "kọ́", "H"],
      ["easy", "kọ", "kọ", "M"],
      ["easy", "kọ̀", "kọ̀", "L"],
      ["medium", "ọkọ́", "ọ kọ́", "M H"],
      ["medium", "ọkọ", "ọ kọ", "M M"],
      ["medium", "ọkọ̀", "ọ kọ̀", "M L"],
      ["hard", "Ẹ kú àárọ̀", "ẹ kú à á rọ̀", "M H L H L"],
      ["hard", "Ọ̀kan, èjì, ẹ̀ta", "ọ̀ kan è jì ẹ̀ ta", "L M L L L M"],
    ]);
  });

  test("English: statement against question, then focus", () => {
    expect(CARDS.filter((c) => c.lang === "eng").map((c) => [c.tier, ...show(c)])).toEqual([
      ["easy", "Yes.", "yes", "fall"],
      ["easy", "Yes?", "yes", "rise"],
      ["easy", "No.", "no", "fall"],
      ["easy", "No?", "no", "rise"],
      ["medium", "Okay.", "o kay", "mid fall"],
      ["medium", "Okay?", "o kay", "mid rise"],
      ["medium", "Really?", "rea lly", "low rise"],
      [
        "hard",
        "I never said SHE stole my money.",
        "I nev er said SHE stole my mon ey",
        "mid mid mid mid fall low low low low",
      ],
      [
        "hard",
        "I never said she STOLE my money.",
        "I nev er said she STOLE my mon ey",
        "mid mid mid mid mid fall low low low",
      ],
      ["hard", "You're leaving tomorrow?", "you're lea ving to mor row", "mid mid mid mid low rise"],
    ]);
  });

  test("every language has cards at every tier, in tier order", () => {
    expect(TIERS).toEqual(["easy", "medium", "hard"]);
    for (const l of LANGUAGES) {
      const tiers = CARDS.filter((c) => c.lang === l.id).map((c) => c.tier);
      for (const t of TIERS) expect([l.id, t, tiers.includes(t)]).toEqual([l.id, t, true]);
      expect(tiers).toEqual([...tiers].sort((a, b) => TIERS.indexOf(a) - TIERS.indexOf(b)));
    }
  });

  test("easy is one syllable; medium two or three; hard four or more", () => {
    for (const c of CARDS) {
      const n = c.syllables.length;
      const ok = c.tier === "easy" ? n === 1 : c.tier === "medium" ? n === 2 || n === 3 : n >= 4;
      expect([c.id, c.tier, n, ok]).toEqual([c.id, c.tier, n, true]);
    }
  });

  test("a card's syllables spell its text (letters only, any case)", () => {
    for (const c of CARDS)
      expect([c.id, letters(c.syllables.map((s) => s.text).join(""))]).toEqual([c.id, letters(c.text)]);
  });

  test("Chinese cards have one syllable per character", () => {
    for (const c of CARDS.filter((c) => c.lang === "cmn" || c.lang === "yue"))
      for (const s of c.syllables) expect([c.id, [...letters(s.text)].length]).toEqual([c.id, 1]);
  });

  test("every tone a card asks for is in its language's pack", () => {
    for (const c of CARDS) {
      const inventory = Object.keys(tones(c.lang));
      for (const s of c.syllables) expect([c.id, inventory.includes(s.tone)]).toEqual([c.id, true]);
    }
  });

  test("ids are unique; labels are plain ASCII (the engine echoes them back)", () => {
    expect(new Set(CARDS.map((c) => c.id)).size).toBe(CARDS.length);
    for (const c of CARDS)
      for (const s of c.syllables) expect([c.id, s.label]).toEqual([c.id, expect.stringMatching(/^[a-z']+$/)]);
  });

  test("every card has an English gloss", () => {
    for (const c of CARDS) expect([c.id, c.gloss.length > 0]).toEqual([c.id, true]);
  });

  test("the 一杯水 card carries the synthetic sample, labelled as synthetic; no other card has one", () => {
    expect(cardById("yi-bei-shui")?.sample).toEqual({ url: "/samples/spoken-413.wav", synthetic: true });
    expect(CARDS.filter((c) => c.sample).map((c) => c.id)).toEqual(["yi-bei-shui"]);
  });

  test("the page opens on Mandarin 一杯水: three syllables, with the sample (a lone level tone grades worst cold)", () => {
    expect(DEFAULT_CARD.id).toBe("yi-bei-shui");
    expect(DEFAULT_CARD.lang).toBe("cmn");
    expect(DEFAULT_CARD.syllables).toHaveLength(3);
    expect(DEFAULT_CARD.sample).toBeDefined();
    expect(CARDS).toContain(DEFAULT_CARD);
  });

  test("cardById returns undefined for an unknown id", () => {
    expect(cardById("nope")).toBeUndefined();
  });

  test("cardsFor lists a language's cards at one tier, in order", () => {
    expect(cardsFor("cmn", "easy").map((c) => c.id)).toEqual(["ma1", "ma2", "ma3", "ma4"]);
    expect(cardsFor("eng", "hard")).toHaveLength(3);
    for (const l of LANGUAGES)
      for (const t of TIERS) for (const c of cardsFor(l.id, t)) expect([c.lang, c.tier]).toEqual([l.id, t]);
  });

  test("firstCard is the first card of a language at a tier", () => {
    expect(firstCard("yue", "easy").id).toBe(cardsFor("yue", "easy")[0]?.id as string);
    expect(firstCard("yor", "hard").tier).toBe("hard");
  });
});

describe("what a card shows", () => {
  test("Chinese cards show their romanisation; Latin-script cards their syllables, dotted", () => {
    expect(romanLine(cardById("yi-bei-shui") as Card)).toBe("yì bēi shuǐ");
    expect(romanLine(cardById("yue-ngo-hai") as Card)).toBe("ngo5 hai6 hoeng1 gong2 jan4");
    expect(romanLine(cardById("eng-okay-rise") as Card)).toBe("o·kay");
    expect(romanLine(cardById("yor-e-ku-aaro") as Card)).toBe("ẹ·kú·à·á·rọ̀");
  });

  test("a card button's second line: romanisation, or the gloss where the text is already Latin", () => {
    expect(optionSub(cardById("ma1") as Card)).toBe("mā");
    expect(optionSub(cardById("yor-oko-ml") as Card)).toBe("vehicle, boat");
    expect(optionSub(cardById("eng-yes-rise") as Card)).toBe("a question: rising");
  });

  test("the status line asks for the text, with its romanisation where there is one", () => {
    expect(sayLine(cardById("yi-bei-shui") as Card)).toBe("一杯水 (yì bēi shuǐ)");
    expect(sayLine(cardById("eng-okay-rise") as Card)).toBe("Okay?");
  });
});

describe("syllableShape", () => {
  test("passes the syllable's place and the tone before it", () => {
    const c = cardById("mama-ma-ma") as Card;
    expect(c.syllables.map((_, i) => syllableShape(c, i))).toEqual([
      [5, 5],
      [2, 2],
      [5, 1],
      [2, 1, 4],
    ]);
  });

  test("an index past the card throws", () => {
    expect(() => syllableShape(cardById("ma1") as Card, 1)).toThrow();
  });
});

describe("capFor", () => {
  test("one-syllable to three-syllable cards keep the 4 s cap", () => {
    for (const c of CARDS.filter((c) => c.syllables.length <= 3)) expect(capFor(c)).toBe(CAP_MS);
  });

  test("longer cards get 700 ms more per syllable, up to the most the recorder keeps", () => {
    expect(capFor(cardById("hua-she-tian-zu") as Card)).toBe(CAP_MS + 700);
    for (const c of CARDS) expect(capFor(c)).toBeLessThanOrEqual(MAX_CAP_MS);
    expect(Math.max(...CARDS.map(capFor))).toBe(CAP_MS + 6 * 700);
  });
});

describe("buildRequest", () => {
  test("is the request the engine grades for 一杯水, as the Python tests write it", () => {
    expect(buildRequest(cardById("yi-bei-shui") as Card)).toEqual({
      grading: { accent: "cmn-standard", style: null, style_weight: 0.0 },
      intended: {
        id: "intended",
        targets: [
          { tone: "4", lexical_variants: [], label: "yi" },
          { tone: "1", lexical_variants: [], label: "bei" },
          { tone: "3", lexical_variants: [], label: "shui" },
        ],
      },
      distractors: [],
      external: [],
      compare_accents: [],
    });
  });

  test("grades each card in its own language's accent, against only its stated tones", () => {
    for (const c of CARDS) {
      const r = buildRequest(c);
      expect(r.grading.accent).toBe(languageById(c.lang).accent);
      expect(r.intended.targets.map((t) => t.tone)).toEqual(c.syllables.map((s) => s.tone));
    }
  });
});
