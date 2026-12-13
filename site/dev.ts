// Local dev: builds the site (the real engine when ENGINE_DIR is set, otherwise the dev fake
// engine) and serves site/dist on http://localhost:8000 with the headers from public/_headers,
// routing pages as Workers static assets does (/demo serves demo.html).
//
//   bun run dev                                    fake engine
//   ENGINE_DIR=/path/to/wasm-out bun run dev       the real engine
//   PORT=9000 bun run dev
import { existsSync, statSync } from "node:fs";
import { join, normalize, resolve } from "node:path";
import { build } from "./build";

/** The file in dist that serves `pathname`, or null (outside dist, or not served). */
export function assetPath(pathname: string): string | null {
  let path: string;
  try {
    path = decodeURIComponent(pathname);
  } catch {
    return null;
  }
  const rel = normalize(path).replace(/^\/+/, "");
  if (rel.startsWith("..") || rel === "_headers") return null;
  if (rel === "" || rel === ".") return "index.html";
  if (!rel.includes(".")) return `${rel}.html`;
  return rel;
}

/** The headers of public/_headers' `/*` block (the only block it has). */
export function headersFor(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  let inAll = false;
  for (const line of text.split("\n")) {
    if (line.trim() === "") continue;
    if (!/^\s/.test(line)) {
      inAll = line.trim() === "/*";
      continue;
    }
    if (!inAll) continue;
    const at = line.indexOf(":");
    if (at > 0) out[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return out;
}

if (import.meta.main) {
  const dist = resolve(import.meta.dir, "dist");
  const engineDir = process.env.ENGINE_DIR ? resolve(process.env.ENGINE_DIR) : undefined;
  await build({ out: dist, engineDir, fake: !engineDir });
  const headers = headersFor(await Bun.file(join(dist, "_headers")).text());
  const server = Bun.serve({
    hostname: "localhost",
    port: Number(process.env.PORT ?? 8000),
    fetch(req) {
      const rel = assetPath(new URL(req.url).pathname);
      const file = rel && join(dist, rel);
      if (!file || !existsSync(file) || !statSync(file).isFile())
        return new Response("Not found", { status: 404, headers });
      return new Response(Bun.file(file), { headers });
    },
  });
  console.log(`tonalkit.tech (${engineDir ? "real engine" : "dev fake engine"}) on ${server.url}`);
}
