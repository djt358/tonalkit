// R148: the language switch. Which languages it offers, whether each one's cards are open yet,
// where a link lands, and where each tab points.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { LECTS } from "../../app/lects.js";
import { languageList, landing, languageHref, languageLabel } from "../../app/languages.js";

const deck = (lect, statuses, meta = {}) =>
  JSON.stringify({ deck: { id: `${lect}-x`, lect, ...meta }, card: statuses.map((status, i) => ({ id: `c${i}`, text: "a", status })) });

/** A fetcher over {lect: deck JSON | undefined (404) | Error (offline)}. */
const serving = (decks) => async (url) => {
  const lect = Object.keys(LECTS).find((l) => url === `../deck/${LECTS[l].deck}.json`);
  const body = decks[lect];
  if (body instanceof Error) throw body;
  return body === undefined ? { ok: false, status: 404 } : { ok: true, text: async () => body };
};
const states = async (decks, dev = false) =>
  Object.fromEntries((await languageList(serving(decks), dev)).map((l) => [l.lect, l.state]));

test("every language names its deck, and that deck is published in its own language", () => {
  for (const [lect, { deck: id, name, endonym, endonymLang }] of Object.entries(LECTS)) {
    assert.ok(name && endonym && endonymLang, lect);
    const { deck: meta } = JSON.parse(readFileSync(new URL(`../../deck/${id}.json`, import.meta.url), "utf8"));
    assert.deepEqual([meta.id, meta.lect], [id, lect]);
  }
});

test("a language is open only when every card is approved, else its cards are being checked", async () => {
  assert.deepEqual(await states({ cmn: deck("cmn", ["approved", "approved"]), yor: deck("yor", ["unverified"]) }), {
    cmn: "open",
    yor: "checking",
  });
  assert.equal((await states({ yor: deck("yor", ["approved", "unverified"]) })).yor, "checking");
  assert.equal((await states({ yor: deck("yor", ["approved"]) })).yor, "open");
  assert.equal((await states({ yor: deck("yor", []) })).yor, "checking");
});

test("R149: a draft deck is open before anyone has approved its cards", async () => {
  assert.equal((await states({ yor: deck("yor", ["unverified"], { draft: true }) })).yor, "open");
  assert.equal((await states({ yor: deck("yor", ["unverified"], { draft: false }) })).yor, "checking");
  assert.equal((await states({ yor: deck("yor", ["unverified"], { draft: "yes" }) })).yor, "checking", "only true counts");
  assert.equal((await states({ yor: deck("yor", [], { draft: true }) })).yor, "checking", "no cards, nothing to open");
});

test("dev mode opens a language whose cards aren't approved, as it shows them all", async () => {
  assert.equal((await states({ yor: deck("yor", ["unverified"]) }, true)).yor, "open");
});

test("a deck that is missing, unreadable or unreachable is left out, and never breaks the page", async () => {
  const cmn = deck("cmn", ["approved"]);
  assert.deepEqual(await states({ cmn }), { cmn: "open" });
  assert.deepEqual(await states({ cmn, yor: "<html>" }), { cmn: "open" });
  assert.deepEqual(await states({ cmn, yor: new TypeError("offline") }), { cmn: "open" });
  assert.deepEqual(await states({}), {});
});

test("languages come in alphabetical order, whatever their state: no language is ranked first", async () => {
  const list = await languageList(serving({ cmn: deck("cmn", ["unverified"]), yor: deck("yor", ["approved"]) }), false);
  const names = list.map((l) => l.name);
  assert.deepEqual(names, [...names].sort((a, b) => a.localeCompare(b, "en")));
  assert.equal(names.length, Object.keys(LECTS).length);
});

const both = (cmn, yor) => [{ lect: "cmn", state: cmn }, { lect: "yor", state: yor }];

test("a link's deck decides the language, whatever else is on the phone or open", () => {
  assert.equal(landing({ deck: "yor-v1", stored: ["cmn"], languages: both("open", "checking") }), "yor");
  assert.equal(landing({ deck: "s05-v1", stored: ["yor"], languages: both("open", "open") }), "cmn");
});

test("a link with no deck resumes the one language with recordings", () => {
  assert.equal(landing({ deck: null, stored: ["yor"], languages: both("open", "open") }), "yor");
  assert.equal(landing({ deck: null, stored: ["cmn"], languages: both("open", "open") }), "cmn");
});

test("a link with no deck goes to the only open language", () => {
  assert.equal(landing({ deck: null, stored: [], languages: both("open", "checking") }), "cmn");
  assert.equal(landing({ deck: null, stored: [], languages: both("checking", "open") }), "yor");
});

test("with several to choose from, a link with no deck asks instead of assuming one", () => {
  assert.equal(landing({ deck: null, stored: [], languages: both("open", "open") }), null);
  assert.equal(landing({ deck: null, stored: ["cmn", "yor"], languages: both("open", "open") }), null);
});

test("with none open it falls back to the default, whose own errors then show", () => {
  assert.equal(landing({ deck: null, stored: [], languages: [] }), "cmn");
});

test("a tab links to its deck and keeps dev mode, dropping anything else", () => {
  assert.equal(languageHref("", { deck: "yor-v1" }), "?deck=yor-v1");
  assert.equal(languageHref("?deck=s05-v1", { deck: "yor-v1" }), "?deck=yor-v1");
  assert.equal(languageHref("?dev=1&deck=standin", { deck: "yor-v1" }), "?dev=1&deck=yor-v1");
  assert.equal(languageHref("?new=1&deck=s05-v1", { deck: "yor-v1" }), "?deck=yor-v1", "never clears another language");
});

test("a tab shows the language's own name beside its English one, once when they match", () => {
  assert.deepEqual(languageLabel({ name: "Mandarin", endonym: "中文", endonymLang: "zh" }), [
    { text: "Mandarin", lang: "en" },
    { text: "中文", lang: "zh" },
  ]);
  assert.deepEqual(languageLabel({ name: "Yorùbá", endonym: "Yorùbá", endonymLang: "yo" }), [{ text: "Yorùbá", lang: "yo" }]);
});
