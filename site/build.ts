// Builds tonalkit.tech into site/dist/: the two pages (the developer page's code highlighted
// here, at build time) and their stylesheet, the page bundle
// (demo.js), the engine worker (worker.js, with every language's pack baked in as text), the kit's
// capture worklet, the WASM engine from ENGINE_DIR (scripts/build-wasm.sh output), the samples,
// _headers, the docs under docs/ (docs.ts: Astro + Starlight) and the volunteer recording kit
// under contribute/ (kit/assemble-site.sh). Static output only.
//
//   ENGINE_DIR=/path/to/wasm-out bun build.ts       release
//   TONALKIT_FAKE_ENGINE=1 bun build.ts             dev: canned results, the page says so
//   OUT=/somewhere bun build.ts                     another output directory
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { buildDocs } from "./docs";
import { highlightHtml } from "./src/build/highlight";
import { CONTRIBUTE_PATH, contributeCsp, contributeHeaders, kitMetaCsp } from "./src/contribute/headers";
import { deckReady, homeWithYoruba, YOR_DECK_ID, YORUBA_PATH, yorubaPage } from "./src/contribute/yoruba";

const SITE = import.meta.dir;
const ROOT = resolve(SITE, "..");

export const CSP =
  "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'";
const ENGINE_FILES = ["tonalkit_wasm.js", "tonalkit_wasm_bg.wasm"];
/** The demo's languages (src/demo/languages.ts): each needs packs/<id>/<id>.toml. */
export const PACK_IDS = ["cmn", "yue", "yor", "eng"] as const;

/** Each pack's TOML and calibration (null when the pack ships none: the engine's seed applies). */
export function readPacks(root: string): Record<string, { toml: string; calib: string | null }> {
  const packs: Record<string, { toml: string; calib: string | null }> = {};
  for (const id of PACK_IDS) {
    const calib = join(root, "packs", id, `${id}.calib.json`);
    packs[id] = {
      toml: readFileSync(join(root, "packs", id, `${id}.toml`), "utf8"),
      calib: existsSync(calib) ? readFileSync(calib, "utf8") : null,
    };
  }
  return packs;
}

export interface BuildOptions {
  out: string;
  engineDir: string | undefined;
  fake: boolean;
}

async function bundle(entry: string, name: string, out: string, define: Record<string, string>): Promise<void> {
  const result = await Bun.build({
    entrypoints: [join(SITE, entry)],
    outdir: out,
    naming: `${name}.js`,
    target: "browser",
    format: "esm",
    minify: true,
    sourcemap: "none",
    define,
  });
  if (!result.success) throw new AggregateError(result.logs, `bundling ${entry} failed`);
}

/** The volunteer kit at /contribute/ (R130): kit/assemble-site.sh's output, unchanged, and its
 * own CSP appended to _headers. The script refuses audio in what it assembles. */
export function buildContribute(out: string): void {
  const dir = join(out, CONTRIBUTE_PATH);
  const run = Bun.spawnSync(["bash", join(ROOT, "kit/assemble-site.sh"), dir], { stderr: "pipe", stdout: "pipe" });
  if (run.exitCode !== 0) throw new Error(`kit/assemble-site.sh failed: ${run.stderr.toString()}`);
  const csp = contributeCsp(kitMetaCsp(readFileSync(join(dir, "app/index.html"), "utf8")));
  const headersFile = join(out, "_headers");
  writeFileSync(headersFile, `${readFileSync(headersFile, "utf8").trimEnd()}\n${contributeHeaders(csp)}`);
}

export async function build({ out, engineDir, fake }: BuildOptions): Promise<void> {
  if (!fake) {
    if (!engineDir)
      throw new Error(
        "ENGINE_DIR is not set: point it at scripts/build-wasm.sh's output, or set TONALKIT_FAKE_ENGINE=1 for a dev build",
      );
    for (const f of ENGINE_FILES) {
      if (!existsSync(join(engineDir, f)))
        throw new Error(`ENGINE_DIR has no ${f} (expected tonalkit_wasm.js and tonalkit_wasm_bg.wasm)`);
    }
  }
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });

  const define = {
    __FAKE_ENGINE__: JSON.stringify(fake),
    __PACKS__: JSON.stringify(readPacks(ROOT)),
  };
  await bundle("src/demo/main.ts", "demo", out, define);
  await bundle("src/engine/worker.ts", "worker", out, define);

  // capture.js loads its worklet relative to its own module URL: next to demo.js.
  cpSync(join(ROOT, "kit/app/capture-worklet.js"), join(out, "capture-worklet.js"));
  for (const page of ["demo.html", "style.css"]) cpSync(join(SITE, "src/pages", page), join(out, page));
  // R143: the Yoruba link and the home page's line for it open the kit only once the deck is approved.
  const yorReady = deckReady(readFileSync(join(ROOT, "kit/deck", `${YOR_DECK_ID}.json`), "utf8"));
  const home = homeWithYoruba(readFileSync(join(SITE, "src/pages/index.html"), "utf8"), yorReady);
  writeFileSync(join(out, "index.html"), highlightHtml(home));
  mkdirSync(join(out, YORUBA_PATH), { recursive: true });
  writeFileSync(join(out, YORUBA_PATH, "index.html"), yorubaPage(yorReady));
  cpSync(join(SITE, "public"), out, { recursive: true, filter: (src) => !src.endsWith("README.md") });
  mkdirSync(join(out, "samples"), { recursive: true });
  cpSync(join(ROOT, "fixtures/spoken-413.wav"), join(out, "samples/spoken-413.wav"));

  if (!fake && engineDir) {
    mkdirSync(join(out, "engine"), { recursive: true });
    for (const f of ENGINE_FILES) cpSync(join(engineDir, f), join(out, "engine", f));
  }

  const headers = readFileSync(join(out, "_headers"), "utf8");
  if (!headers.includes(`Content-Security-Policy: ${CSP}`)) throw new Error("public/_headers does not carry the CSP");
  await buildDocs(out);
  buildContribute(out);
  const page = readFileSync(join(out, "demo.js"), "utf8");
  if (page.includes("tonalkit_wasm")) throw new Error("demo.js names the engine: only the worker may load it");
  writeFileSync(join(out, "build.json"), `${JSON.stringify({ fake, engine: Boolean(engineDir) && !fake })}\n`);
}

if (import.meta.main) {
  const fake = process.env.TONALKIT_FAKE_ENGINE === "1";
  const out = resolve(process.env.OUT ?? join(SITE, "dist"));
  await build({ out, engineDir: process.env.ENGINE_DIR ? resolve(process.env.ENGINE_DIR) : undefined, fake });
  console.log(`built ${out}${fake ? " (fake engine: dev only)" : ""}`);
}
