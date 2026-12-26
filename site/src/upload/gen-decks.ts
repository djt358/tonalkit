// Writes src/upload/known-decks.json from kit/deck/*.json: each deck's id, its lect (R143), the sha256 of its exact
// bytes (what the kit records, kit/app/deck.js) and the cards the kit shows: the approved ones, or every
// card of a draft (R149). Run after a deck changes:
//   bun src/upload/gen-decks.ts
// site/tests/known-decks.test.ts fails while the file is out of date.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import type { KnownDeck } from "./bundle";

const KIT_DECKS = resolve(import.meta.dir, "../../../kit/deck");
export const OUT = resolve(import.meta.dir, "known-decks.json");

export function knownDecks(dir = KIT_DECKS): KnownDeck[] {
  return readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .sort()
    .map((f) => {
      const bytes = readFileSync(join(dir, f));
      const deck = JSON.parse(bytes.toString("utf8")) as {
        deck: { id: string; lect: string; draft?: boolean };
        card: Array<{ id: string; status: string }>;
      };
      return {
        id: deck.deck.id,
        lect: deck.deck.lect,
        sha256: createHash("sha256").update(bytes).digest("hex"),
        cards: deck.card.filter((c) => deck.deck.draft === true || c.status === "approved").map((c) => c.id),
      };
    });
}

export function render(decks: KnownDeck[]): string {
  return `${JSON.stringify(Object.fromEntries(decks.map((d) => [d.id, d])), null, 2)}\n`;
}

if (import.meta.main) {
  writeFileSync(OUT, render(knownDecks()));
  console.log(`wrote ${OUT}`);
}
