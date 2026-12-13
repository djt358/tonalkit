// Builds the docs (site/docs: Astro + Starlight) into OUT/docs and appends their headers to
// OUT/_headers: a CSP that allows exactly the inline scripts the built pages hold
// (src/docs/csp.ts). build.ts calls this after the landing page and the demo are in place.
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { docsCsp, docsHeaders, inlineScripts, overlongLines } from "./src/docs/csp";

const SITE = import.meta.dir;

export async function buildDocs(out: string): Promise<void> {
  process.env.ASTRO_TELEMETRY_DISABLED = "1";
  const { build } = await import("astro");
  const docsOut = join(out, "docs");
  // Astro writes its content cache beside the project; a temp cache keeps parallel builds apart.
  const cacheDir = mkdtempSync(join(tmpdir(), "tonalkit-docs-cache-"));
  try {
    await build({ root: join(SITE, "docs"), outDir: docsOut, cacheDir, logLevel: "warn" });
  } finally {
    rmSync(cacheDir, { recursive: true, force: true });
  }
  cpSync(join(SITE, "public/favicon.svg"), join(docsOut, "favicon.svg"));

  const scripts: string[] = [];
  const pages = (readdirSync(docsOut, { recursive: true }) as string[]).filter((f) => f.endsWith(".html")).sort();
  for (const f of pages) {
    const html = readFileSync(join(docsOut, f), "utf8");
    scripts.push(...inlineScripts(html));
  }
  const headersFile = join(out, "_headers");
  const site = readFileSync(headersFile, "utf8").trimEnd();
  const headers = `${site}\n${docsHeaders(docsCsp(scripts))}\n`;
  // Cloudflare rejects a longer line; better to fail the build than deploy without the policy.
  const long = overlongLines(headers);
  if (long.length) throw new Error(`_headers line ${long.join(", ")} is over Cloudflare's 2,000 characters`);
  writeFileSync(headersFile, headers);
}
