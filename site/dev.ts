// Local dev: builds the site (the real engine when ENGINE_DIR is set, otherwise the dev fake
// engine) and serves site/dist on http://localhost:8000 with the headers from public/_headers,
// routing pages as Workers static assets does (/demo serves demo.html, /docs/ docs/index.html).
//
//   bun run dev                                    fake engine
//   ENGINE_DIR=/path/to/wasm-out bun run dev       the real engine
//   PORT=9000 bun run dev
import { existsSync, statSync } from "node:fs";
import { join, normalize, resolve } from "node:path";
import { build } from "./build";

/** The files in dist that may serve `pathname`, best first: none if it is outside dist or not
 * served. Pages are served without .html (/demo), and directories by their index.html
 * (/docs/quickstart/), as Workers static assets serve them. */
export function assetCandidates(pathname: string): string[] {
  let path: string;
  try {
    path = decodeURIComponent(pathname);
  } catch {
    return [];
  }
  const rel = normalize(path).replace(/^\/+/, "");
  if (rel.startsWith("..") || rel === "_headers") return [];
  if (rel === "" || rel === ".") return ["index.html"];
  if (rel.endsWith("/")) return [`${rel}index.html`];
  const last = rel.slice(rel.lastIndexOf("/") + 1);
  if (!last.includes(".")) return [`${rel}.html`, `${rel}/index.html`];
  return [rel];
}

/** The first file that may serve `pathname`, or null (outside dist, or not served). */
export function assetPath(pathname: string): string | null {
  return assetCandidates(pathname)[0] ?? null;
}

/** Whether a _headers URL pattern (a path with at most one `*` splat) matches `pathname`. */
export function pathMatches(pattern: string, pathname: string): boolean {
  const literal = (s: string) => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
  const [head, ...rest] = pattern.split("*");
  const source = rest.length ? `${literal(head ?? "")}.*${literal(rest.join("*"))}` : literal(pattern);
  return new RegExp(`^${source}$`).test(pathname);
}

/** The headers _headers gives `pathname`: every matching rule in file order; a later rule's value
 * for the same header is joined to the earlier one, and `! Name` detaches what earlier rules set. */
export function headersFor(text: string, pathname = "/"): Record<string, string> {
  const out: Record<string, string> = {};
  let applies = false;
  for (const line of text.split("\n")) {
    const t = line.trim();
    if (t === "" || t.startsWith("#")) continue;
    if (!/^\s/.test(line)) {
      applies = pathMatches(t, pathname);
      continue;
    }
    if (!applies) continue;
    if (t.startsWith("! ")) {
      delete out[t.slice(2).trim()];
      continue;
    }
    const at = t.indexOf(":");
    if (at <= 0) continue;
    const name = t.slice(0, at).trim();
    const value = t.slice(at + 1).trim();
    out[name] = name in out ? `${out[name]}, ${value}` : value;
  }
  return out;
}

if (import.meta.main) {
  const dist = resolve(import.meta.dir, "dist");
  const engineDir = process.env.ENGINE_DIR ? resolve(process.env.ENGINE_DIR) : undefined;
  await build({ out: dist, engineDir, fake: !engineDir });
  const rules = await Bun.file(join(dist, "_headers")).text();
  const server = Bun.serve({
    hostname: "localhost",
    port: Number(process.env.PORT ?? 8000),
    fetch(req) {
      const { pathname } = new URL(req.url);
      const headers = headersFor(rules, pathname);
      const file = assetCandidates(pathname)
        .map((rel) => join(dist, rel))
        .find((f) => existsSync(f) && statSync(f).isFile());
      if (!file) return new Response("Not found", { status: 404, headers });
      return new Response(Bun.file(file), { headers });
    },
  });
  console.log(`tonalkit.tech (${engineDir ? "real engine" : "dev fake engine"}) on ${server.url}`);
}
