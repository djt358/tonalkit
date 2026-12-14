import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { build, CSP } from "../build";
import { headersFor } from "../dev";
import { CONTRIBUTE_PATH, contributeCsp, contributeHeaders, directives, kitMetaCsp } from "../src/contribute/headers";

const KIT_APP = join(import.meta.dir, "../../kit/app/index.html");
const tmp = mkdtempSync(join(tmpdir(), "tonalkit-contribute-"));
afterAll(() => rmSync(tmp, { recursive: true, force: true }));

describe("kitMetaCsp", () => {
  test("reads the policy from the kit page's meta tag", () => {
    const html = `<head><meta http-equiv="Content-Security-Policy" content="default-src 'self'; media-src 'self' blob:"></head>`;
    expect(kitMetaCsp(html)).toBe("default-src 'self'; media-src 'self' blob:");
  });

  test("refuses a page without one, so the kit can't ship unguarded", () => {
    expect(() => kitMetaCsp("<head><title>x</title></head>")).toThrow("Content-Security-Policy");
  });

  test("reads the real kit page", () => {
    const csp = kitMetaCsp(readFileSync(KIT_APP, "utf8"));
    expect(directives(csp).get("connect-src")).toBe("'self'");
    expect(directives(csp).get("media-src")).toBe("'self' blob:");
  });
});

describe("directives", () => {
  test("splits a policy by directive, trimming, last empty part ignored", () => {
    const d = directives(" default-src 'self' ;img-src data: ; ");
    expect([...d.entries()]).toEqual([
      ["default-src", "'self'"],
      ["img-src", "data:"],
    ]);
  });

  test("a directive with no value keeps an empty string", () => {
    expect(directives("upgrade-insecure-requests").get("upgrade-insecure-requests")).toBe("");
  });
});

describe("contributeCsp", () => {
  const meta = kitMetaCsp(readFileSync(KIT_APP, "utf8"));
  const csp = contributeCsp(meta);
  const d = directives(csp);

  test("keeps every directive of the kit's own policy, unchanged", () => {
    for (const [name, value] of directives(meta)) expect(d.get(name)).toBe(value);
  });

  test("adds what a meta tag can't say: no framing, no plugins", () => {
    expect(d.get("frame-ancestors")).toBe("'none'");
    expect(d.get("object-src")).toBe("'none'");
  });

  test("allows nothing off the site: every source is 'self', 'none', blob: or data:", () => {
    for (const [, value] of d) {
      for (const source of value.split(/\s+/).filter(Boolean))
        expect(["'self'", "'none'", "blob:", "data:"]).toContain(source);
    }
  });

  test("never allows wasm or eval: the kit runs no engine", () => {
    expect(csp).not.toContain("unsafe");
  });

  test("does not duplicate a directive the kit already sets", () => {
    expect(contributeCsp("default-src 'self'; object-src 'none'")).toBe(
      "default-src 'self'; object-src 'none'; frame-ancestors 'none'",
    );
  });

  test("a stricter kit value wins over the added one", () => {
    expect(directives(contributeCsp("default-src 'none'; frame-ancestors 'none'")).get("frame-ancestors")).toBe(
      "'none'",
    );
  });
});

describe("contributeHeaders", () => {
  const csp = contributeCsp(kitMetaCsp(readFileSync(KIT_APP, "utf8")));
  const site = readFileSync(join(import.meta.dir, "../public/_headers"), "utf8").trimEnd();
  const all = `${site}\n${contributeHeaders(csp)}`;

  test("starts and ends with a blank line, so it appends cleanly", () => {
    const block = contributeHeaders(csp);
    expect(block.startsWith("\n")).toBe(true);
    expect(block.endsWith("\n")).toBe(true);
  });

  test("the kit gets exactly one CSP, its own, not the site's joined to it", () => {
    for (const path of [`${CONTRIBUTE_PATH}`, `${CONTRIBUTE_PATH}app/`, `${CONTRIBUTE_PATH}app/app.js`]) {
      const h = headersFor(all, path);
      expect(h["Content-Security-Policy"]).toBe(csp);
    }
  });

  test("the kit keeps the site's other policies and is kept out of search", () => {
    const h = headersFor(all, `${CONTRIBUTE_PATH}app/`);
    expect(h["Permissions-Policy"]).toBe("microphone=(self)");
    expect(h["Referrer-Policy"]).toBe("no-referrer");
    expect(h["X-Content-Type-Options"]).toBe("nosniff");
    expect(h["X-Robots-Tag"]).toBe("noindex, nofollow");
  });

  test("every other page keeps the site's CSP and stays indexable", () => {
    for (const path of ["/", "/demo", "/contributors", "/style.css"]) {
      const h = headersFor(all, path);
      expect(h["Content-Security-Policy"]).toBe(CSP);
      expect(h["X-Robots-Tag"]).toBeUndefined();
    }
  });
});

describe("a build serves the volunteer kit at /contribute/", async () => {
  const out = join(tmp, "site");
  await build({ out, engineDir: undefined, fake: true });
  const dir = join(out, "contribute");

  test("with the kit's layout: entry, app, copy, consent and every approved deck", () => {
    for (const f of [
      "index.html",
      "redirect.js",
      "app/index.html",
      "app/app.js",
      "app/capture-worklet.js",
      "app/standin/deck.json",
      "copy.json",
      "CONSENT.md",
    ])
      expect(existsSync(join(dir, f))).toBe(true);
    const decks = readdirSync(join(import.meta.dir, "../../kit/deck")).filter((f) => f.endsWith(".json"));
    expect(decks.length).toBeGreaterThan(0);
    for (const f of decks) expect(existsSync(join(dir, "deck", f))).toBe(true);
  });

  test("byte for byte the kit volunteers consented under", () => {
    const kit = join(import.meta.dir, "../../kit");
    for (const f of ["CONSENT.md", "copy.json", "app/index.html", "app/app.js", "app/export.js"])
      expect(readFileSync(join(dir, f))).toEqual(readFileSync(join(kit, f)));
  });

  test("with no audio anywhere in it", () => {
    const files = readdirSync(dir, { recursive: true }) as string[];
    expect(files.some((f) => /\.(wav|m4a|mp3|aac|caf|flac|ogg|opus|webm|aif|aiff)$/i.test(f))).toBe(false);
  });

  test("and the kit's own headers block in _headers", () => {
    const h = headersFor(readFileSync(join(out, "_headers"), "utf8"), "/contribute/app/");
    expect(h["Content-Security-Policy"]).toBe(contributeCsp(kitMetaCsp(readFileSync(KIT_APP, "utf8"))));
  });

  test("leaves the site's own CSP for the landing page and the demo", () => {
    const rules = readFileSync(join(out, "_headers"), "utf8");
    expect(headersFor(rules, "/")["Content-Security-Policy"]).toBe(CSP);
    expect(headersFor(rules, "/demo")["Content-Security-Policy"]).toBe(CSP);
  });

  test("the landing page links to it", () => {
    expect(readFileSync(join(out, "index.html"), "utf8")).toContain(`href="${CONTRIBUTE_PATH}"`);
  });

  test("every primary 'try the demo' call to action has 'contribute' beside it", () => {
    const home = readFileSync(join(out, "index.html"), "utf8");
    const demo = readFileSync(join(out, "demo.html"), "utf8");
    const nav = (page: string) => page.match(/<nav aria-label="Site">([\s\S]*?)<\/nav>/)?.[1] ?? "";
    expect(nav(home)).toContain('class="nav-cta" href="/demo"');
    expect(nav(home)).toContain(`class="nav-cta-secondary" href="${CONTRIBUTE_PATH}"`);
    expect(nav(demo)).toContain(`class="nav-cta-secondary" href="${CONTRIBUTE_PATH}"`);
    // The hero's buttons and the closing band: the demo and contribute side by side.
    const hero = home.match(/<p class="cta">([\s\S]*?)<\/p>/)?.[1] ?? "";
    const band = home.match(/<section class="cta-band"[\s\S]*?<\/section>/)?.[0] ?? "";
    for (const group of [hero, band]) {
      expect(group).toContain('href="/demo"');
      expect(group).toContain(`href="${CONTRIBUTE_PATH}"`);
    }
  });

  test("the nav styles its secondary call to action", () => {
    const css = readFileSync(join(out, "style.css"), "utf8");
    expect(css).toContain(".site-header nav a.nav-cta-secondary");
    expect(css).toContain(".button-outline-light");
  });
});
