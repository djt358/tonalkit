// R143: tonalkit.tech/yoruba, the link a Yoruba volunteer shares, and the home page's line for it.
// Both open the kit's Yoruba deck only once a native speaker has approved its cards; until then
// the link says the cards are being checked, and the home page doesn't mention it.
import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { LECTS } from "../../kit/app/lects.js";
import { CSP } from "../build";
import { deckReady, homeWithYoruba, YOR_DECK_ID, YORUBA_PATH, yorubaPage } from "../src/contribute/yoruba";

const deck = (statuses: string[]) =>
  JSON.stringify({
    deck: { id: YOR_DECK_ID, lect: "yor" },
    card: statuses.map((status, i) => ({ id: `c${i}`, status })),
  });
const HOME = readFileSync(new URL("../src/pages/index.html", import.meta.url), "utf8");

describe("R143: the Yoruba link", () => {
  test("lives at /yoruba/ and points at the kit's Yoruba deck", () => {
    expect(YORUBA_PATH).toBe("yoruba");
    expect(YOR_DECK_ID).toBe("yor-v1");
  });

  test("the deck is ready only when every card is approved", () => {
    expect(deckReady(deck(["approved", "approved"]))).toBe(true);
    expect(deckReady(deck(["approved", "unverified"]))).toBe(false);
    expect(deckReady(deck(["unverified"]))).toBe(false);
    expect(deckReady(deck([]))).toBe(false);
    expect(deckReady("not json")).toBe(false);
  });

  test("R149: a draft deck is ready as it is, and ours is open today", () => {
    const draft = (d: unknown, card = [{ id: "a", status: "unverified" }]) =>
      JSON.stringify({ deck: { id: YOR_DECK_ID, lect: "yor", draft: d }, card });
    expect(deckReady(draft(true))).toBe(true);
    expect(deckReady(draft(false))).toBe(false);
    expect(deckReady(draft("yes"))).toBe(false);
    expect(deckReady(draft(true, []))).toBe(false);
    expect(deckReady(readFileSync(new URL(`../../kit/deck/${YOR_DECK_ID}.json`, import.meta.url), "utf8"))).toBe(true);
  });

  test("ready: it forwards to the kit with the deck, with no script (the site's CSP allows none inline)", () => {
    const page = yorubaPage(true);
    expect(page).toContain('<meta http-equiv="refresh" content="0; url=/contribute/?deck=yor-v1">');
    expect(page).toContain('<a href="/contribute/?deck=yor-v1">');
    expect(page).not.toMatch(/<script|\sstyle=|\son\w+=/);
    expect(CSP).toContain("default-src 'self'");
  });

  test("ready or not, a shared link previews as an invitation in Yorùbá's own spelling", () => {
    for (const ready of [true, false]) {
      const page = yorubaPage(ready);
      expect(page).toContain('<meta property="og:title" content="Speak Yorùbá? Lend us your voice">');
      expect(page).toContain('<meta property="og:url" content="https://tonalkit.tech/yoruba/">');
      expect(page).toContain('<html lang="en">');
      expect(page).toContain('<meta name="referrer" content="no-referrer">');
    }
  });

  test("not ready: it says the cards are being checked and never opens the kit", () => {
    const page = yorubaPage(false);
    expect(page).not.toContain("refresh");
    expect(page).not.toContain("/contribute/?deck");
    expect(page).toContain("being checked by a native speaker");
  });

  test("the home page has the Yoruba line next to the Mandarin one, kept only when the deck is ready", () => {
    expect(HOME).toContain("<!-- contribute:yor -->");
    const shown = homeWithYoruba(HOME, true);
    const hidden = homeWithYoruba(HOME, false);
    expect(shown).toContain('<b>Speak Yorùbá?</b> <a href="/yoruba/">Lend us your voice</a>');
    expect(shown).not.toContain("contribute:yor");
    expect(hidden).not.toContain("Yorùbá");
    expect(hidden).not.toContain("contribute:yor");
    expect(hidden).toContain("<b>Speak Mandarin?</b>");
  });

  test("each home line opens its own language, and the general links leave the choice to the page (R148)", () => {
    expect(HOME).toContain(`<b>Speak Mandarin?</b> <a href="/contribute/?deck=${LECTS.cmn.deck}">`);
    expect(YOR_DECK_ID).toBe(LECTS.yor.deck);
    expect(HOME.match(/href="\/contribute\/">Contribute/g)?.length).toBe(3);
  });

  test("a home page with a broken marker pair is refused, not half-stripped", () => {
    expect(() => homeWithYoruba("<p>a</p><!-- contribute:yor --><p>b</p>", false)).toThrow("contribute:yor");
  });
});
