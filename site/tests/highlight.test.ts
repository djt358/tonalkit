import { describe, expect, test } from "bun:test";
import { decodeEntities, highlightHtml, LANGUAGES } from "../src/build/highlight";

const block = (lang: string, code: string) => `<pre tabindex="0"><code class="language-${lang}">${code}</code></pre>`;

describe("highlightHtml", () => {
  test("colours each language the page uses, with classes only (the CSP forbids inline styles)", () => {
    for (const lang of LANGUAGES) {
      const out = highlightHtml(block(lang, lang === "json" ? '{ "a": 1 }' : "let x = 1 // note"));
      expect(out).toContain('<span class="hljs-');
      expect(out).not.toContain("style=");
      expect(out).toContain(`class="hljs language-${lang}"`);
    }
  });

  test("keeps the text exactly: stripping the tags gives back the source, entities and all", () => {
    const src = 'let pack = from_toml(&amp;toml)?; // "a" &lt;b&gt;';
    const out = highlightHtml(block("rust", src));
    const text = out.replace(/<[^>]+>/g, "");
    expect(decodeEntities(text)).toBe(decodeEntities(src));
  });

  test("escapes what it emits: code text can never become markup", () => {
    const out = highlightHtml(block("javascript", "const s = &quot;&lt;script&gt;alert(1)&lt;/script&gt;&quot;;"));
    expect(out).not.toContain("<script>");
    expect(out).toContain("&lt;script&gt;");
  });

  test("leaves blocks without a language, and everything outside blocks, untouched", () => {
    const page = `<p>a &amp; b</p>${block("rust", "fn main() {}").replace(' class="language-rust"', "")}<p>c</p>`;
    expect(highlightHtml(page)).toBe(page);
  });

  test("highlights every block on a page, not just the first", () => {
    const out = highlightHtml(block("python", "import json") + block("bash", "echo hi"));
    expect(out.match(/class="hljs language-/g)?.length).toBe(2);
  });

  test("refuses a language it wasn't set up for, so a typo fails the build instead of shipping grey", () => {
    expect(() => highlightHtml(block("rsut", "fn main() {}"))).toThrow("rsut");
  });

  test("is deterministic", () => {
    const page = block("swift", "let a = try analyze(pcm: samples)");
    expect(highlightHtml(page)).toBe(highlightHtml(page));
  });
});

describe("decodeEntities", () => {
  test("decodes the entities HTML source uses, &amp; last so nothing is decoded twice", () => {
    expect(decodeEntities("&lt;a&gt; &quot;b&quot; &#39;c&#39; &amp;lt;")).toBe("<a> \"b\" 'c' &lt;");
  });
});
