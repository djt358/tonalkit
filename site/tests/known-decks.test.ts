import { describe, expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { knownDecks, OUT, render } from "../src/upload/gen-decks";
import { KNOWN_DECKS } from "../src/upload/known-decks";

describe("known decks (R131)", () => {
  test("known-decks.ts is up to date with kit/deck/*.json (else: bun src/upload/gen-decks.ts)", () => {
    expect(readFileSync(OUT, "utf8")).toBe(render(knownDecks()));
  });

  test("lists the published deck with its approved cards and never the stand-in", () => {
    const deck = KNOWN_DECKS["s05-v1"];
    expect(deck?.sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(deck?.cards.length).toBeGreaterThan(50);
    expect(Object.keys(KNOWN_DECKS)).not.toContain("standin");
    expect(deck?.lect).toBe("cmn");
  });

  test("R143, R149: lists the Yoruba deck with its lect and, as it is a draft, every card", () => {
    const deck = KNOWN_DECKS["yor-v1"];
    expect(deck?.lect).toBe("yor");
    const json = JSON.parse(readFileSync(new URL("../../kit/deck/yor-v1.json", import.meta.url), "utf8"));
    expect(json.deck.draft).toBe(true);
    expect(deck?.cards).toEqual(json.card.map((c: { id: string }) => c.id));
  });

  test("a deck that is not a draft lists only its approved cards", () => {
    const dir = mkdtempSync(join(tmpdir(), "decks-"));
    const card = [
      { id: "a", status: "approved" },
      { id: "b", status: "unverified" },
    ];
    writeFileSync(join(dir, "p.json"), JSON.stringify({ deck: { id: "p", lect: "yor" }, card }));
    writeFileSync(join(dir, "q.json"), JSON.stringify({ deck: { id: "q", lect: "yor", draft: true }, card }));
    expect(knownDecks(dir).map((d) => d.cards)).toEqual([["a"], ["a", "b"]]);
    rmSync(dir, { recursive: true });
  });

  // R149. A phone records with the deck it loaded and may send days later; the server takes only a
  // deck it knows byte for byte. So a published deck never changes: a correction or an approval
  // makes the next one (yor-v2) and this file stays. Add a line here when a deck is published.
  test("a published deck never changes: publish a new version instead", () => {
    const published = {
      "s05-v1": "f1e447f5269b69edc828845d01878e44992b557e5d38ab16e780b366c640a8fc",
      "yor-v1": "f1767c7a72ac91ca19445efc418b3363c7df2ed7f3a0810db55bad4015324c29",
    };
    expect(Object.fromEntries(Object.values(KNOWN_DECKS).map((d) => [d.id, d.sha256]))).toEqual(published);
  });
});
