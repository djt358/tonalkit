import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { build, CSP } from "../build";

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

    test("bakes the Mandarin pack into the worker as text", () => {
      expect(read(out, "worker.js")).toContain('lect = "cmn"');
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

  test("a fake-engine dev build needs no ENGINE_DIR and says it is fake", async () => {
    const out = join(tmp, "dev");
    await build({ out, engineDir: undefined, fake: true });
    expect(read(out, "demo.js")).toContain("Dev build");
    expect(existsSync(join(out, "engine"))).toBe(false);
  });
});
