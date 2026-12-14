// The volunteer recording kit (kit/) served at tonalkit.tech/contribute/ (R130). The kit carries
// its own CSP as a meta tag; the site-wide `/*` CSP has no `media-src blob:`, which the kit needs
// to play a take back, and browsers enforce every policy they're given. So build.ts appends a
// `/contribute/*` block that detaches the site's CSP and sends the kit's own policy as a header,
// plus the two directives a meta tag can't carry.

/** Where the kit lives on tonalkit.tech. */
export const CONTRIBUTE_PATH = "/contribute/";

/** The directives a meta-tag CSP can't set, added to the header unless the kit sets them. */
const HEADER_ONLY: ReadonlyArray<[string, string]> = [
  ["object-src", "'none'"],
  ["frame-ancestors", "'none'"],
];

/** The policy in a page's `<meta http-equiv="Content-Security-Policy">`; throws if it has none. */
export function kitMetaCsp(html: string): string {
  const m = html.match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"/i);
  if (!m?.[1]) throw new Error("the kit page has no Content-Security-Policy meta tag");
  return m[1];
}

/** A policy's directives in order, by name. */
export function directives(csp: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const part of csp.split(";")) {
    const t = part.trim();
    if (!t) continue;
    const at = t.search(/\s/);
    out.set(at < 0 ? t : t.slice(0, at), at < 0 ? "" : t.slice(at + 1).trim());
  }
  return out;
}

/** The header CSP for the kit: its own policy, then the header-only directives it lacks. */
export function contributeCsp(meta: string): string {
  const d = directives(meta);
  for (const [name, value] of HEADER_ONLY) if (!d.has(name)) d.set(name, value);
  return [...d].map(([name, value]) => (value ? `${name} ${value}` : name)).join("; ");
}

/** The `_headers` block for the kit, to append after the site-wide `/*` block. */
export function contributeHeaders(csp: string): string {
  return [
    "",
    `${CONTRIBUTE_PATH}*`,
    "  ! Content-Security-Policy",
    `  Content-Security-Policy: ${csp}`,
    "  X-Robots-Tag: noindex, nofollow",
    "",
  ].join("\n");
}
