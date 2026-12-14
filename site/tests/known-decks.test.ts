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
  });
});
