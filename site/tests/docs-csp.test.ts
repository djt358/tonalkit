import { describe, expect, test } from "bun:test";
import { createHash } from "node:crypto";
import {
  DOCS_HEADERS_PATH,
  docsCsp,
  docsHeaders,
  HEADERS_LINE_LIMIT,
  inlineScripts,
  overlongLines,
  sha256,
} from "../src/docs/csp";

const b64 = (s: string) => `'sha256-${createHash("sha256").update(s, "utf8").digest("base64")}'`;

describe("inlineScripts", () => {
  test("the bodies of scripts without src, verbatim (whitespace and all)", () => {
    const html = `<script>\n\ta()\n</script><script type="module">b()</script><script aria-hidden="true"> c </script>`;
    expect(inlineScripts(html)).toEqual(["\n\ta()\n", "b()", " c "]);
  });
  test("skips external scripts and JSON data blocks", () => {
    const html = `<script type="module" src="/x.js"></script><script src='/y.js'></script><script type="application/ld+json">{}</script>`;
    expect(inlineScripts(html)).toEqual([]);
  });
  test("an empty inline script still counts (its hash is the empty string's)", () => {
    expect(inlineScripts("<script></script>")).toEqual([""]);
  });
  test("no scripts", () => {
    expect(inlineScripts("<p>hi</p>")).toEqual([]);
  });
});

describe("sha256", () => {
  test("is the CSP source expression of the UTF-8 bytes", () => {
    expect(sha256("")).toBe("'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU='");
    expect(sha256("声调")).toBe(b64("声调"));
  });
});

describe("docsCsp", () => {
  test("hashes are deduplicated and sorted, so the same pages always give the same policy", () => {
    const a = docsCsp(["b()", "a()", "b()"]);
    const b = docsCsp(["a()", "b()", "a()"]);
    expect(a).toBe(b);
    const scripts = [b64("a()"), b64("b()")].sort().join(" ");
    expect(a).toContain(`script-src 'self' 'wasm-unsafe-eval' ${scripts};`);
  });
  test("keeps the site's lockdown; WebAssembly only for search, and no workers from elsewhere", () => {
    const csp = docsCsp([]);
    for (const d of [
      "default-src 'self'",
      "style-src 'self'",
      "img-src 'self' data:",
      "connect-src 'self'",
      "object-src 'none'",
      "base-uri 'none'",
      "frame-ancestors 'none'",
    ])
      expect(csp).toContain(d);
    expect(csp).toContain("script-src 'self' 'wasm-unsafe-eval'");
    expect(csp).not.toContain("worker-src");
    expect(csp).not.toMatch(/script-src[^;]*unsafe-inline/);
    expect(csp).not.toContain(" 'unsafe-eval'");
  });
  test("no inline scripts: no inline script is allowed", () => {
    expect(docsCsp([])).toContain("script-src 'self' 'wasm-unsafe-eval';");
  });
  test("style attributes are the one inline allowance; style elements and sheets stay same-origin", () => {
    const csp = docsCsp(["a()"]);
    expect(csp).toContain("style-src 'self';");
    expect(csp).toContain("style-src-attr 'unsafe-inline';");
    expect(csp.match(/unsafe-inline/g)).toHaveLength(1);
  });
});

describe("docsHeaders", () => {
  const block = docsHeaders("default-src 'self'");
  test("detaches the site-wide CSP and microphone permission before setting its own", () => {
    const lines = block.split("\n");
    expect(lines[1]).toBe(DOCS_HEADERS_PATH);
    expect(DOCS_HEADERS_PATH).toBe("/docs/*");
    const at = (l: string) => lines.indexOf(l);
    expect(at("  ! Content-Security-Policy")).toBeGreaterThan(0);
    expect(at("  Content-Security-Policy: default-src 'self'")).toBeGreaterThan(at("  ! Content-Security-Policy"));
    expect(at("  Permissions-Policy: microphone=()")).toBeGreaterThan(at("  ! Permissions-Policy"));
  });
  test("caches Astro's content-hashed assets for a year", () => {
    expect(block).toContain("/docs/_astro/*\n  Cache-Control: public, max-age=31536000, immutable");
  });
  test("starts and ends with a blank line, so it appends cleanly to any _headers", () => {
    expect(block.startsWith("\n")).toBe(true);
    expect(block.endsWith("\n")).toBe(false);
  });
});

describe("overlongLines", () => {
  test("Cloudflare's limit is 2,000 characters a line", () => {
    expect(HEADERS_LINE_LIMIT).toBe(2000);
  });
  test("names the lines past the limit, 1-based; a line at the limit is fine", () => {
    const at = "x".repeat(HEADERS_LINE_LIMIT);
    expect(overlongLines(`/*\n${at}\n${at}y\n`)).toEqual([3]);
    expect(overlongLines("")).toEqual([]);
  });
  test("the docs' block fits with many inline scripts", () => {
    const scripts = Array.from({ length: 25 }, (_, i) => `s${i}()`);
    expect(overlongLines(docsHeaders(docsCsp(scripts)))).toEqual([]);
  });
});
