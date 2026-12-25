// R148: the language switch. One tab per language in lects.js, in alphabetical order (no language is
// ranked first); a language whose cards aren't open yet says they are being checked. A tab is a
// plain link to that language's deck, so Back works and each language keeps its own session.
import { DEFAULT_LECT, LECTS, lectHint } from "./lects.js";
import { deckUrl, isDraft } from "./deck.js";

/** "open" (every card approved, or a draft deck or dev mode, which show them all) or "checking". */
function deckState(text, dev) {
  const { deck, card: cards } = JSON.parse(text);
  return cards.length > 0 && (dev || isDraft(deck) || cards.every((c) => c.status === "approved")) ? "open" : "checking";
}

/**
 * The languages whose deck is published here. One that can't be read is left out: the switch must
 * never stop someone from recording.
 * @returns {Promise<{lect: string, name: string, endonym: string, endonymLang: string,
 *   deck: string, state: "open"|"checking"}[]>}
 */
export async function languageList(fetcher = fetch, dev = false) {
  const all = await Promise.all(
    Object.entries(LECTS).map(async ([lect, { name, endonym, endonymLang, deck }]) => {
      try {
        const res = await fetcher(deckUrl(deck), { cache: "no-cache" });
        return res.ok ? { lect, name, endonym, endonymLang, deck, state: deckState(await res.text(), dev) } : null;
      } catch {
        return null;
      }
    }),
  );
  return all.filter(Boolean).sort((a, b) => a.name.localeCompare(b.name, "en"));
}

/**
 * The language a link opens: its deck's, else the one with a session on this phone, else the only
 * open one. null: there are several, so ask.
 * @param {{deck: string|null, stored: string[], languages: {lect: string, state: string}[]}} args
 */
export function landing({ deck, stored, languages }) {
  if (deck) return lectHint(deck);
  if (stored.length === 1) return stored[0];
  const open = languages.filter((l) => l.state === "open");
  if (open.length === 1) return open[0].lect;
  return open.length ? null : DEFAULT_LECT;
}

/** A tab's link: that language's deck, in dev mode if this page is. */
export function languageHref(search, { deck }) {
  const dev = new URLSearchParams(search).get("dev") === "1";
  return `?${new URLSearchParams({ ...(dev && { dev: "1" }), deck })}`;
}

/** The parts of a tab's name, each with its language for screen readers. */
export function languageLabel({ name, endonym, endonymLang }) {
  const own = { text: endonym, lang: endonymLang };
  return name === endonym ? [own] : [{ text: name, lang: "en" }, own];
}
