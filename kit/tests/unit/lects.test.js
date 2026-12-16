// R143: the kit records more than one language. A deck's lect picks the copy, the consent, the
// background questions and how a card's text is tagged; Mandarin stays exactly as it was.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import {
  DEFAULT_LECT, LECTS, lectOf, lectHint, copyUrl, consentUrl, speakerQuestions, defaultSpeaker, faceLang, noteLang,
} from "../../app/lects.js";
import { SPEAKER_OPTIONS, DEFAULT_SPEAKER } from "../../app/session.js";

const deckDir = new URL("../../deck/", import.meta.url);

test("Mandarin is the default and keeps its files, questions and answers", () => {
  assert.equal(DEFAULT_LECT, "cmn");
  assert.equal(copyUrl("cmn"), "../copy.json");
  assert.equal(consentUrl("cmn"), "../CONSENT.md");
  assert.deepEqual(speakerQuestions("cmn"), SPEAKER_OPTIONS);
  assert.deepEqual(defaultSpeaker("cmn"), DEFAULT_SPEAKER);
});

test("Yoruba has its own copy and consent next to the Mandarin ones", () => {
  assert.equal(copyUrl("yor"), "../copy.yor.json");
  assert.equal(consentUrl("yor"), "../CONSENT.yor.md");
});

test("Yoruba asks two questions, both declinable, and fixes how the cards look", () => {
  assert.deepEqual(speakerQuestions("yor"), {
    background: ["native", "heritage", "learner", "prefer_not"],
    grew_up_hearing: ["nigeria", "benin_togo", "other", "prefer_not"],
  });
  for (const values of Object.values(speakerQuestions("yor"))) assert.ok(values.includes("prefer_not"));
  assert.deepEqual(defaultSpeaker("yor"), {
    background: "prefer_not",
    grew_up_hearing: "prefer_not",
    script: "latin",
    reading: "tone_marks",
  });
});

test("defaultSpeaker hands out a fresh object each time", () => {
  const a = defaultSpeaker("yor");
  a.background = "native";
  assert.equal(defaultSpeaker("yor").background, "prefer_not");
});

test("an unknown lect is Mandarin's, so an old deck without one still works", () => {
  assert.equal(lectOf({ id: "s05-v1", lect: "cmn" }), "cmn");
  assert.equal(lectOf({ id: "x" }), "cmn");
  assert.equal(lectOf({ id: "x", lect: "zzz" }), "cmn");
  assert.equal(lectOf(undefined), "cmn");
  assert.equal(lectOf({ id: "yor-v1", lect: "yor" }), "yor");
});

test("the deck id in the link hints the lect before the deck loads (for the first screens' words)", () => {
  assert.equal(lectHint("yor-v1"), "yor");
  assert.equal(lectHint("yor-v2"), "yor");
  assert.equal(lectHint("s05-v1"), "cmn");
  assert.equal(lectHint(null), "cmn");
  assert.equal(lectHint(""), "cmn");
  assert.equal(lectHint("yorx-v1"), "cmn", "only the whole first part counts");
});

test("a card's text is tagged so the phone picks the right glyphs; Yoruba notes are English", () => {
  assert.equal(faceLang("cmn", "simplified"), "zh-Hans");
  assert.equal(faceLang("cmn", "traditional"), "zh-Hant");
  assert.equal(faceLang("yor", "latin"), "yo");
  assert.equal(noteLang("cmn", "traditional"), "zh-Hant", "a Mandarin note names characters");
  assert.equal(noteLang("yor", "latin"), "en");
});

test("every deck the kit ships names a lect the kit knows, and its id hints that lect", () => {
  for (const file of readdirSync(deckDir).filter((f) => f.endsWith(".json"))) {
    const { deck } = JSON.parse(readFileSync(new URL(file, deckDir), "utf8"));
    assert.ok(Object.hasOwn(LECTS, deck.lect), `${file}: lect ${deck.lect}`);
    if (deck.lect !== DEFAULT_LECT) assert.equal(lectHint(deck.id), deck.lect, file);
  }
});
