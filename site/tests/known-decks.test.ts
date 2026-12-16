import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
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

  test("R141: lists the Yoruba deck with its lect, and only the cards a native speaker approved", () => {
    const deck = KNOWN_DECKS["yor-v1"];
    expect(deck?.lect).toBe("yor");
    const json = JSON.parse(readFileSync(new URL("../../kit/deck/yor-v1.json", import.meta.url), "utf8"));
    const approved = json.card
      .filter((c: { status: string }) => c.status === "approved")
      .map((c: { id: string }) => c.id);
    expect(deck?.cards).toEqual(approved);
  });
});
