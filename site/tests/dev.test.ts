import { describe, expect, test } from "bun:test";
import { assetCandidates, assetPath, headersFor, pathMatches } from "../dev";

describe("assetPath (the dev server's routing, as Workers static assets route)", () => {
  test("pages without .html", () => {
    expect(assetPath("/")).toBe("index.html");
    expect(assetPath("/demo")).toBe("demo.html");
    expect(assetPath("/demo.html")).toBe("demo.html");
  });
  test("files as they are", () => {
    expect(assetPath("/engine/tonalkit_wasm_bg.wasm")).toBe("engine/tonalkit_wasm_bg.wasm");
    expect(assetPath("/samples/spoken-413.wav")).toBe("samples/spoken-413.wav");
  });
  test("nothing outside dist, and _headers is not served", () => {
    // A rooted path normalises ".." away at the root: it stays inside dist.
    expect(assetPath("/../package.json")).toBe("package.json");
    expect(assetPath("/%2e%2e/%2e%2e/package.json")).toBe("package.json");
    expect(assetPath("/%E0%A4%A")).toBeNull();
    expect(assetPath("/_headers")).toBeNull();
    expect(assetCandidates("/_headers")).toEqual([]);
  });
});

describe("assetCandidates (directory pages, as Astro builds the docs)", () => {
  test("a trailing slash serves the directory's index.html", () => {
    expect(assetCandidates("/docs/")).toEqual(["docs/index.html"]);
    expect(assetCandidates("/docs/guides/grade-a-word/")).toEqual(["docs/guides/grade-a-word/index.html"]);
  });
  test("no slash: the .html file first, then the directory's index.html", () => {
    expect(assetCandidates("/docs")).toEqual(["docs.html", "docs/index.html"]);
    expect(assetCandidates("/demo")).toEqual(["demo.html", "demo/index.html"]);
  });
  test("the root and files are one candidate each", () => {
    expect(assetCandidates("/")).toEqual(["index.html"]);
    expect(assetCandidates("/docs/_astro/x.css")).toEqual(["docs/_astro/x.css"]);
  });
  test("undecodable paths have none", () => {
    expect(assetCandidates("/%E0%A4%A")).toEqual([]);
  });
});

describe("pathMatches (a _headers URL pattern, one splat)", () => {
  test("literal paths match exactly", () => {
    expect(pathMatches("/demo", "/demo")).toBe(true);
    expect(pathMatches("/demo", "/demo/")).toBe(false);
  });
  test("a splat matches anything, including nothing", () => {
    expect(pathMatches("/*", "/")).toBe(true);
    expect(pathMatches("/docs/*", "/docs/")).toBe(true);
    expect(pathMatches("/docs/*", "/docs/a/b.css")).toBe(true);
    expect(pathMatches("/docs/*", "/docs")).toBe(false);
    expect(pathMatches("/docs/*", "/demo")).toBe(false);
    expect(pathMatches("/*.css", "/a/style.css")).toBe(true);
  });
  test("regex characters in the pattern are literal", () => {
    expect(pathMatches("/a.b", "/axb")).toBe(false);
    expect(pathMatches("/a+(b)", "/a+(b)")).toBe(true);
  });
});

describe("headersFor (_headers rules in file order, as Cloudflare applies them)", () => {
  const text = "/*\n  A: 1\n  B: x: y\n\n/other\n  C: 2\n";
  test("every path gets the /* headers, values may hold colons", () => {
    expect(headersFor(text)).toEqual({ A: "1", B: "x: y" });
  });
  test("a later matching rule adds its headers; `! Name` detaches what earlier rules set", () => {
    const rules = "/*\n  A: 1\n  B: 2\n\n/docs/*\n  ! A\n  A: 3\n  C: 4\n\n/docs/_astro/*\n  ! B\n";
    expect(headersFor(rules, "/")).toEqual({ A: "1", B: "2" });
    expect(headersFor(rules, "/docs/")).toEqual({ A: "3", B: "2", C: "4" });
    expect(headersFor(rules, "/docs/_astro/x.js")).toEqual({ A: "3", C: "4" });
  });
  test("the same header from two rules is joined, as Cloudflare joins it", () => {
    expect(headersFor("/*\n  A: 1\n/x\n  A: 2\n", "/x")).toEqual({ A: "1, 2" });
  });
  test("comments and blank lines are skipped", () => {
    expect(headersFor("# c\n/*\n  # also\n  A: 1\n", "/")).toEqual({ A: "1" });
  });
  test("the real file carries the CSP", async () => {
    const real = await Bun.file(`${import.meta.dir}/../public/_headers`).text();
    expect(headersFor(real)["Content-Security-Policy"]).toContain("connect-src 'self'");
  });
});
