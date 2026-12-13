// The docs (tonalkit.tech/docs, built by Astro + Starlight) get their own Content-Security-Policy.
// Starlight emits a few inline scripts (theme, sidebar state), which the site-wide
// `script-src 'self'` would block. Rather than open the docs to inline script, the build hashes
// exactly the scripts the built pages contain and allows only those, in a /docs/* block appended to
// dist/_headers (Cloudflare applies _headers rules in file order; `! Name` detaches what an earlier
// rule set).
//
// Style attributes are allowed inline (`style-src-attr 'unsafe-inline'`): Expressive Code colours
// every syntax token with one, so hashing them would grow the header with every code sample, past
// Cloudflare's 2,000 characters per _headers line. A style attribute can't run script, and the
// docs are static pages built from this repository, with no user content to inject one.
import { createHash } from "node:crypto";

export const DOCS_HEADERS_PATH = "/docs/*";

const SCRIPT = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
/** Cloudflare's limit on one line of a _headers file. */
export const HEADERS_LINE_LIMIT = 2000;

/** The body of every inline <script> (no src, and executable: not a JSON data block), verbatim. */
export function inlineScripts(html: string): string[] {
  const out: string[] = [];
  for (const m of html.matchAll(SCRIPT)) {
    const attrs = m[1] ?? "";
    if (/\ssrc\s*=/i.test(` ${attrs}`)) continue;
    const type = /\stype\s*=\s*["']?([^"'\s>]+)/i.exec(` ${attrs}`)?.[1]?.toLowerCase();
    if (type && type !== "module" && type !== "text/javascript" && type !== "application/javascript") continue;
    out.push(m[2] ?? "");
  }
  return out;
}

/** The CSP source expression for `text`: 'sha256-<base64 of its UTF-8 bytes>'. */
export function sha256(text: string): string {
  return `'sha256-${createHash("sha256").update(text, "utf8").digest("base64")}'`;
}

const sources = (texts: string[]) => [...new Set(texts.map(sha256))].sort();

/** The docs' policy: the site's lockdown, plus exactly the inline scripts the built pages hold. */
export function docsCsp(scripts: string[]): string {
  const s = sources(scripts);
  return [
    "default-src 'self'",
    // 'wasm-unsafe-eval': Starlight's search (Pagefind) runs its index lookups in WebAssembly.
    ["script-src 'self' 'wasm-unsafe-eval'", ...s].join(" "),
    "style-src 'self'",
    "style-src-attr 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

/** The lines of a _headers file longer than Cloudflare accepts, by 1-based line number. */
export function overlongLines(text: string): number[] {
  return text
    .split("\n")
    .map((line, i) => (line.length > HEADERS_LINE_LIMIT ? i + 1 : 0))
    .filter((n) => n > 0);
}

/** The _headers rules for the docs, to append after the site-wide `/*` block. */
export function docsHeaders(csp: string): string {
  return [
    "",
    DOCS_HEADERS_PATH,
    "  ! Content-Security-Policy",
    `  Content-Security-Policy: ${csp}`,
    "  ! Permissions-Policy",
    "  Permissions-Policy: microphone=()",
    "",
    "/docs/_astro/*",
    "  Cache-Control: public, max-age=31536000, immutable",
  ].join("\n");
}
