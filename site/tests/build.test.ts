import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { build, CSP, PACK_IDS, readPacks } from "../build";
import { LANGUAGES } from "../src/demo/languages";

const tmp = mkdtempSync(join(tmpdir(), "tonalkit-site-"));
afterAll(() => rmSync(tmp, { recursive: true, force: true }));

const read = (dir: string, f: string) => readFileSync(join(dir, f), "utf8");

function engineDir(): string {
  const dir = join(tmp, "engine-out");
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "tonalkit_wasm.js"), "export default async function init() {}\n");
  writeFileSync(join(dir, "tonalkit_wasm_bg.wasm"), new Uint8Array([0, 97, 115, 109]));
  return dir;
}

describe("build", () => {
  test("refuses to build without an engine unless the fake engine is asked for", async () => {
    await expect(build({ out: join(tmp, "none"), engineDir: undefined, fake: false })).rejects.toThrow("ENGINE_DIR");
  });

  test("refuses an ENGINE_DIR without the wasm-bindgen output", async () => {
    await expect(build({ out: join(tmp, "bad"), engineDir: tmp, fake: false })).rejects.toThrow("tonalkit_wasm");
  });

  describe("a release build", async () => {
    const out = join(tmp, "release");
    await build({ out, engineDir: engineDir(), fake: false });

    test("writes the pages, bundles, worklet, engine, samples and headers", () => {
      for (const f of [
        "index.html",
        "demo.html",
        "style.css",
        "demo.js",
        "worker.js",
        "capture-worklet.js",
        "engine/tonalkit_wasm.js",
        "engine/tonalkit_wasm_bg.wasm",
        "samples/spoken-413.wav",
        "favicon.svg",
        "_headers",
      ]) {
        expect(existsSync(join(out, f))).toBe(true);
      }
    });

    test("the page bundle never loads the engine: only the worker names it", () => {
      expect(read(out, "demo.js")).not.toContain("tonalkit_wasm");
      expect(read(out, "worker.js")).toContain("/engine/tonalkit_wasm.js");
    });

    test("leaves the fake engine and its fixture out", () => {
      for (const f of ["demo.js", "worker.js"]) {
        expect(read(out, f)).not.toContain("Dev build");
        expect(read(out, f)).not.toContain('tonalkit.explain.v1","frame_ms"');
        expect(read(out, f)).not.toContain("0.7302967");
      }
    });

    test("bakes every language's pack into the worker as text, and none into the page", () => {
      for (const id of PACK_IDS) expect(read(out, "worker.js")).toContain(`lect = "${id}"`);
      expect(read(out, "demo.js")).not.toContain("lect = ");
      expect(read(out, "worker.js")).toContain("heard_threshold");
      expect(read(out, "demo.js")).not.toContain("heard_threshold");
    });

    test("the headers carry the exact CSP and policies", () => {
      const h = read(out, "_headers");
      expect(CSP).toBe(
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
      );
      expect(h).toContain(`Content-Security-Policy: ${CSP}`);
      expect(h).toContain("Permissions-Policy: microphone=(self)");
      expect(h).toContain("Referrer-Policy: no-referrer");
      expect(h).toContain("X-Content-Type-Options: nosniff");
    });

    test("pages load no third-party anything and have no inline script or style", () => {
      for (const f of ["index.html", "demo.html"]) {
        const page = read(out, f);
        expect(page).not.toMatch(/<(script|link|img)[^>]+(src|href)="(https?:)?\/\//);
        expect(page).not.toMatch(/<script(?![^>]*\bsrc=)[^>]*>/);
        expect(page).not.toMatch(/<style|\sstyle="/);
        expect(page).toContain("Your voice never leaves this device. No accounts, no analytics, no cookies.");
      }
      expect(read(out, "demo.html")).toContain("Research preview: scores use unfitted starting values.");
    });
  });

  describe("the developer page", async () => {
    const out = join(tmp, "home");
    await build({ out, engineDir: undefined, fake: true });
    const page = read(out, "index.html");

    test("ships its code blocks highlighted at build time, as classes", () => {
      for (const lang of ["rust", "swift", "python", "javascript", "bash", "json"])
        expect(page).toContain(`<code class="hljs language-${lang}">`);
      expect(page).toContain('<span class="hljs-keyword">let</span>');
      expect(page).not.toMatch(/<code class="language-/);
    });

    test("needs no script at all: tabs and highlighting are plain HTML and CSS", () => {
      expect(page).not.toMatch(/<script/);
    });

    test("styles every highlight class it emits", () => {
      const css = read(out, "style.css");
      const used = new Set([...page.matchAll(/class="(hljs-[\w-]+)/g)].map((m) => m[1]));
      expect(used.size).toBeGreaterThan(3);
      for (const c of used) expect(css).toContain(`.${c}`);
    });

    test("leaves the demo page's markup as written", () => {
      expect(read(out, "demo.html")).toBe(readFileSync(join(import.meta.dir, "../src/pages/demo.html"), "utf8"));
    });
  });

  test("a fake-engine dev build needs no ENGINE_DIR and says it is fake", async () => {
    const out = join(tmp, "dev");
    await build({ out, engineDir: undefined, fake: true });
    expect(read(out, "demo.js")).toContain("Dev build");
    expect(existsSync(join(out, "engine"))).toBe(false);
  });
});

describe("readPacks", () => {
  test("reads a pack for every language the demo offers", () => {
    expect([...PACK_IDS]).toEqual(LANGUAGES.map((l) => l.id));
  });

  test("Mandarin ships its calibration; the seed packs ship none and get the engine's seed", () => {
    const packs = readPacks(join(import.meta.dir, "../.."));
    expect(packs.cmn?.calib).toContain('"temperature"');
    for (const id of ["yue", "yor", "eng"]) {
      expect(packs[id]?.toml).toContain(`lect = "${id}"`);
      expect(packs[id]?.calib).toBeNull();
    }
  });
});
