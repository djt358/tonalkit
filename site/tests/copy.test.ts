import { describe, expect, test } from "bun:test";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { LANGUAGES } from "../src/demo/languages";

// Public copy must not rank languages. Volunteers for every lect read these pages, and
// "Mandarin first" read to a Yoruba speaker as "you come second" (DJ, 16 Dec 2026).
const site = join(import.meta.dir, "..");
const PUBLIC_COPY = [join(site, "src/pages"), join(site, "docs/src/content")];
const TEXT = /\.(html|md|mdx)$/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) return files(p);
    return TEXT.test(name) ? [p] : [];
  });
}

const NAMES = [...new Set([...LANGUAGES.map((l) => l.name), "Mandarin", "Cantonese", "Yoruba", "English"])];
const RANKING = new RegExp(
  `\\b(${NAMES.join("|")})[\\s-]+(first|only|primarily)\\b|\\b(primary|main) language\\b`,
  "i",
);

describe("public copy", () => {
  const all = PUBLIC_COPY.flatMap(files);

  test("finds the pages it guards", () => {
    expect(all.some((f) => f.endsWith("index.html"))).toBe(true);
    expect(all.some((f) => f.endsWith(".mdx"))).toBe(true);
  });

  test("the pattern catches the phrasing it exists to stop", () => {
    for (const bad of ["Mandarin first", "mandarin-first", "Yoruba only", "our primary language"])
      expect(RANKING.test(bad)).toBe(true);
    for (const ok of [
      "Mandarin, Cantonese and Yoruba",
      "first take",
      "a speaker's first language",
      "MIT or Apache-2.0",
    ])
      expect(RANKING.test(ok)).toBe(false);
  });

  for (const f of all)
    test(`${f.slice(site.length + 1)} ranks no language above another`, () => {
      const hits = readFileSync(f, "utf8")
        .split("\n")
        .flatMap((line, i) => (RANKING.test(line) ? [`${i + 1}: ${line.trim()}`] : []));
      expect(hits).toEqual([]);
    });

  test("the home page eyebrow names the licence", () => {
    const home = readFileSync(join(site, "src/pages/index.html"), "utf8");
    const eyebrow = home.match(/<p class="eyebrow">([\s\S]*?)<\/p>/)?.[1] ?? "";
    expect(eyebrow).toContain("Open source");
    expect(eyebrow).toContain("MIT or Apache-2.0");
  });
});
