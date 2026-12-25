import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { loadDeck, parseDeck, shownCards, deckFromStored, DeckError, sha256Hex, cardFace, cardNote } from "../../app/deck.js";

const STANDIN = new URL("../../app/standin/deck.json", import.meta.url);
const standinBytes = readFileSync(STANDIN);

// A fetch stand-in over a map of URL -> bytes (anything else is a 404).
const fakeFetch = (files) => async (url) => {
  const body = files[url];
  return body === undefined
    ? { ok: false, status: 404 }
    : { ok: true, status: 200, arrayBuffer: async () => Uint8Array.from(body).buffer };
};

const deckBytes = (cards, id = "s05-v1") =>
  Buffer.from(JSON.stringify({ deck: { id, lect: "cmn", version: 1, title: "t" }, card: cards }, null, 1) + "\n\n");
const card = (id, status = "approved", extra = {}) => ({ id, set: "register", text: "一", status, ...extra });

test("the stand-in deck parses and has a gate pair, an isolated and a phrase card", () => {
  const { meta, cards } = parseDeck(standinBytes.toString("utf8"));
  assert.equal(meta.id, "standin-v1");
  assert.deepEqual(cards.map((c) => c.id), ["g01-c", "g01-e", "g02-c", "g02-e", "r01", "r02"]);
  assert.ok(cards.some((c) => c.context === "isolated") && cards.some((c) => c.prompt_note));
  assert.ok(cards.some((c) => c.text_traditional && c.text_traditional !== c.text), "one card differs in traditional");
});

test("R74: a traditional reader sees text_traditional where the card has one, tagged zh-Hant", () => {
  const both = { id: "r02", text: "不对", text_traditional: "不對" };
  const plain = { id: "r01", text: "一" };
  assert.deepEqual(cardFace(both, "traditional"), { text: "不對", lang: "zh-Hant" });
  assert.deepEqual(cardFace(plain, "traditional"), { text: "一", lang: "zh-Hant" });
  assert.deepEqual(cardFace(both, "simplified"), { text: "不对", lang: "zh-Hans" });
  assert.deepEqual(cardFace({ ...both, text_traditional: "" }, "traditional"), { text: "不对", lang: "zh-Hant" });
});

test("R88: a traditional reader sees prompt_note_traditional when the card has it, else prompt_note", () => {
  const both = { prompt_note: "Read it as written: 睡 as in 睡觉.", prompt_note_traditional: "Read it as written: 睡 as in 睡覺." };
  assert.equal(cardNote(both, "traditional"), "Read it as written: 睡 as in 睡覺.");
  assert.equal(cardNote(both, "simplified"), "Read it as written: 睡 as in 睡觉.");
  const plain = { prompt_note: "Read it as written: mài, as in selling." };
  assert.equal(cardNote(plain, "traditional"), plain.prompt_note, "no traditional note: the plain one");
  assert.equal(cardNote({ ...plain, prompt_note_traditional: "" }, "traditional"), plain.prompt_note);
  assert.equal(cardNote({ id: "r01" }, "traditional"), "", "no note at all");
  assert.equal(cardNote({ prompt_note: "" }, "simplified"), "");
});

test("the stand-in deck's g01-e carries both notes (R88)", () => {
  const { cards } = parseDeck(standinBytes.toString("utf8"));
  const g01e = cards.find((c) => c.id === "g01-e");
  assert.match(cardNote(g01e, "traditional"), /睡覺/);
  assert.match(cardNote(g01e, "simplified"), /睡觉/);
});

test("the sha256 is over the exact bytes served (whitespace included)", async () => {
  const bytes = deckBytes([card("a1")]);
  const deck = await loadDeck({ id: "s05-v1", fetcher: fakeFetch({ "../deck/s05-v1.json": bytes }) });
  assert.equal(deck.sha256, createHash("sha256").update(bytes).digest("hex"));
  assert.equal(deck.text, bytes.toString("utf8"));
  assert.equal(deck.standin, false);
  assert.equal(await sha256Hex(new TextEncoder().encode("abc")),
    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
});

test("only approved cards are shown, unless in dev mode", async () => {
  const bytes = deckBytes([card("a1"), card("a2", "unverified"), card("a3")]);
  const fetcher = fakeFetch({ "../deck/s05-v1.json": bytes });
  assert.deepEqual((await loadDeck({ fetcher })).cards.map((c) => c.id), ["a1", "a3"]);
  assert.deepEqual((await loadDeck({ fetcher, dev: true })).cards.map((c) => c.id), ["a1", "a2", "a3"]);
  assert.deepEqual(shownCards([card("x", "unverified")], false), []);
});

test("a deck with no approved cards is refused outside dev mode", async () => {
  const fetcher = fakeFetch({ "../deck/s05-v1.json": deckBytes([card("a1", "unverified")]) });
  await assert.rejects(loadDeck({ fetcher }), DeckError);
});

test("a missing deck is an error, except in dev mode where the stand-in fills in", async () => {
  const fetcher = fakeFetch({ "standin/deck.json": standinBytes });
  await assert.rejects(loadDeck({ fetcher }), /HTTP 404/);
  const dev = await loadDeck({ fetcher, dev: true });
  assert.equal(dev.standin, true);
  assert.equal(dev.id, "standin-v1");
  assert.equal(dev.cards.length, 6);
});

test("?deck=standin picks the stand-in directly in dev mode only", async () => {
  const fetcher = fakeFetch({ "standin/deck.json": standinBytes, "../deck/s05-v1.json": deckBytes([card("a1")]) });
  assert.equal((await loadDeck({ id: "standin", dev: true, fetcher })).id, "standin-v1");
  await assert.rejects(loadDeck({ id: "standin", fetcher }), /HTTP 404/);
});

test("structural errors name the problem", () => {
  assert.throws(() => parseDeck("{"), /not JSON/);
  assert.throws(() => parseDeck('{"card": []}'), /deck.id/);
  assert.throws(() => parseDeck(deckBytes([card("Bad_Id")]).toString()), /bad card id Bad_Id/);
  assert.throws(() => parseDeck(deckBytes([card("a1"), card("a1")]).toString()), /duplicate card id a1/);
  assert.throws(() => parseDeck(deckBytes([{ id: "a1" }]).toString()), /a1 has no text/);
});

test("a stored deck is read back from its own text, not refetched", () => {
  const text = deckBytes([card("a1"), card("a2", "unverified")]).toString();
  const deck = deckFromStored({ id: "s05-v1", sha256: "f".repeat(64), text }, false);
  assert.equal(deck.sha256, "f".repeat(64));
  assert.deepEqual(deck.cards.map((c) => c.id), ["a1"]);
});

test("R143: a Yoruba card shows its text as written, tagged yo, whatever the script value", () => {
  const card = { id: "m01-b", text: "ọkọ̀", pinyin: "ọkọ̀" };
  assert.deepEqual(cardFace(card, "latin", "yor"), { text: "ọkọ̀", lang: "yo" });
  assert.deepEqual(cardFace({ ...card, text_traditional: "x" }, "traditional", "yor"), { text: "ọkọ̀", lang: "yo" });
  assert.deepEqual(cardFace({ text: "一" }, "simplified"), { text: "一", lang: "zh-Hans" }, "no lect: Mandarin");
});

test("R143: the shipped Yoruba deck parses and every card shows its toned spelling", () => {
  const text = readFileSync(new URL("../../deck/yor-v1.json", import.meta.url), "utf8");
  const { meta, cards } = parseDeck(text);
  assert.equal(meta.lect, "yor");
  assert.ok(cards.length >= 30);
  for (const card of cards) assert.equal(card.text, card.pinyin, `${card.id}: the card shows the spelling it is graded on`);
  const marks = cards.map((c) => c.text.normalize("NFD")).join(" ");
  assert.ok(marks.includes("\u0301") && marks.includes("\u0300"), "high and low tones are both marked");
  assert.ok(cards.every((c) => c.prompt_note), "every card carries its English gloss or instructions");
});

test("R149: a draft deck shows every card to volunteers, now and when its session resumes", async () => {
  const text = (draft) => JSON.stringify({ deck: { id: "d-v1", lect: "yor", ...(draft && { draft }) }, card: [
    { id: "a", text: "a", status: "approved" }, { id: "b", text: "b", status: "unverified" },
  ] });
  const fetcher = (body) => async () => ({ ok: true, arrayBuffer: async () => new TextEncoder().encode(body).buffer });
  const ids = (deck) => deck.cards.map((c) => c.id);
  assert.deepEqual(ids(await loadDeck({ id: "d-v1", fetcher: fetcher(text(true)) })), ["a", "b"]);
  assert.deepEqual(ids(await loadDeck({ id: "d-v1", fetcher: fetcher(text(false)) })), ["a"]);
  assert.deepEqual(ids(deckFromStored({ id: "d-v1", sha256: "x", text: text(true) }, false)), ["a", "b"]);
});
