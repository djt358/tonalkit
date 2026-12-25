// R143: tonalkit.tech/yoruba/, the link a Yoruba volunteer shares (kit/GUIDE.yor.md), and the home
// page's line for it. Both open the kit's Yoruba deck once it is a draft open for recording (R149) or
// every card is approved (a native speaker's audit, R91): until then the link says the cards are being checked and the home page
// leaves the line out. A static page, no script: the site's CSP allows none inline.

import { LECTS } from "../../../kit/app/lects.js";

export const YORUBA_PATH = "yoruba";
/** The deck the kit's Yoruba tab opens: change it in kit/app/lects.js. */
export const YOR_DECK_ID: string = LECTS.yor.deck;
const KIT_URL = `/contribute/?deck=${YOR_DECK_ID}`;
const TITLE = "Speak Yorùbá? Lend us your voice";
const BLURB =
  "Read about 40 short Yorùbá words aloud on your phone, about 10 minutes, to help an open-source tone checker hear Yorùbá tones. Nothing is sent until you choose to send it.";
const BEGIN = "<!-- contribute:yor -->";
const END = "<!-- /contribute:yor -->";

/** Whether the deck JSON has cards and is a draft (R149) or has every one approved. */
export function deckReady(json: string): boolean {
  try {
    const { deck, card: cards = [] } = JSON.parse(json) as {
      deck?: { draft?: unknown };
      card?: Array<{ status?: string }>;
    };
    return cards.length > 0 && (deck?.draft === true || cards.every((c) => c.status === "approved"));
  } catch {
    return false;
  }
}

export function yorubaPage(ready: boolean): string {
  const forward = ready ? `\n<meta http-equiv="refresh" content="0; url=${KIT_URL}">` : "";
  const body = ready
    ? `<p><a href="${KIT_URL}">Open the recording page</a></p>`
    : "<p>Our Yorùbá cards are being checked by a native speaker. Please try this link again in a few days.</p>";
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>${TITLE}</title>
<meta name="description" content="${BLURB}">
<meta property="og:title" content="${TITLE}">
<meta property="og:description" content="${BLURB}">
<meta property="og:url" content="https://tonalkit.tech/${YORUBA_PATH}/">${forward}
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/style.css">
</head>
<body>
<main class="section">
<h1>${TITLE}</h1>
${body}
</main>
</body>
</html>
`;
}

/** The home page with its Yoruba line (between the markers) kept when `ready`, else removed. */
export function homeWithYoruba(html: string, ready: boolean): string {
  const start = html.indexOf(BEGIN);
  const end = html.indexOf(END);
  if (start < 0 || end < start) throw new Error(`the home page needs one ${BEGIN} ... ${END} pair`);
  const inner = html.slice(start + BEGIN.length, end);
  return html.slice(0, start) + (ready ? inner.trim() : "") + html.slice(end + END.length);
}
