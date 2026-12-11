import { describe, expect, test } from "bun:test";
import { assetPath, headersFor } from "../dev";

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
  });
});

describe("headersFor (public/_headers, the /* block)", () => {
  const text = "/*\n  A: 1\n  B: x: y\n\n/other\n  C: 2\n";
  test("every path gets the /* headers, values may hold colons", () => {
    expect(headersFor(text)).toEqual({ A: "1", B: "x: y" });
  });
  test("the real file carries the CSP", async () => {
    const real = await Bun.file(`${import.meta.dir}/../public/_headers`).text();
    expect(headersFor(real)["Content-Security-Policy"]).toContain("connect-src 'self'");
  });
});
