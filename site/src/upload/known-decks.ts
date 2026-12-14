// The decks volunteers may record (R131): known-decks.json, which src/upload/gen-decks.ts
// writes from kit/deck/*.json.
import type { KnownDeck } from "./bundle";
import decks from "./known-decks.json";

export const KNOWN_DECKS: Readonly<Record<string, KnownDeck>> = decks;
