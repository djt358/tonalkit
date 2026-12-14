import { describe, expect, test } from "bun:test";
import { consentAllowsUpload, MAX_BYTES, parseBundleName, UPLOAD_PATH } from "../src/upload/bundle";
import { handleUpload, type UploadEnv } from "../src/upload/handler";
import { bundle, DECKS, NAME, session } from "./support/bundle";

describe("parseBundleName", () => {
  test("reads the deck and the code from the kit's file name", () => {
    expect(parseBundleName(NAME)).toEqual({ deck: "s05-v1", code: "ABC234" });
  });

  test.each([
    ["", "empty"],
    ["tonekit-s05-v1-ABC234.ZIP", "upper-case extension"],
    ["tonekit-s05-v1-abc234.zip", "lower-case code"],
    ["tonekit-s05-v1-ABC10O.zip", "0, 1 and O are not in the code alphabet"],
    ["tonekit-s05-v1-ABC2345.zip", "seven characters"],
    ["tonekit--ABC234.zip", "no deck"],
    ["tonekit-../x-ABC234.zip", "a path in the deck"],
    ["tonekit-S05-ABC234.zip", "upper-case deck"],
    [`tonekit-${"a".repeat(41)}-ABC234.zip`, "a deck id over 40 characters"],
    ["other-s05-v1-ABC234.zip", "another prefix"],
  ])("refuses %p (%s)", (name) => {
    expect(parseBundleName(name)).toBeNull();
  });
});

describe("consentAllowsUpload", () => {
  test.each(["v2", "v2.0.1", "v3", "v10.1"])("%p was agreed to with upload in it", (v) => {
    expect(consentAllowsUpload(v)).toBe(true);
  });
  test.each(["v1", "v1.0.1", "v0", "2", "", "standin", "v", "vx"])("%p was not", (v) => {
    expect(consentAllowsUpload(v)).toBe(false);
  });
});

// --- the handler ---------------------------------------------------------------------------

function env(opts: { limited?: boolean; failPut?: boolean } = {}) {
  const puts: Array<{ key: string; bytes: number; options: unknown }> = [];
  const keys: string[] = [];
  const e: UploadEnv = {
    UPLOADS: {
      async put(key, value, options) {
        if (opts.failPut) throw new Error("r2 down");
        puts.push({ key, bytes: (value as Uint8Array).length, options });
        return {};
      },
    },
    UPLOAD_LIMIT: {
      async limit({ key }) {
        keys.push(key);
        return { success: !opts.limited };
      },
    },
  };
  return { e, puts, keys };
}

const ORIGIN = "https://tonalkit.tech";
function req(body: Uint8Array | null, headers: Record<string, string> = {}, method = "POST", path = UPLOAD_PATH) {
  return new Request(`${ORIGIN}${path}`, {
    method,
    body: body as BodyInit | null,
    headers: {
      origin: ORIGIN,
      "content-type": "application/zip",
      "x-bundle-name": NAME,
      "cf-connecting-ip": "203.0.113.9",
      ...(body ? { "content-length": String(body.length) } : {}),
      ...headers,
    },
  });
}

describe("handleUpload", () => {
  test("quarantines the bundle under quarantine/<deck>/<code>.zip with nothing about the sender", async () => {
    const { e, puts } = env();
    const res = await handleUpload(req(bundle()), e, DECKS);
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ ok: true, code: "ABC234" });
    expect(puts).toHaveLength(1);
    expect(puts[0]?.key).toBe("quarantine/s05-v1/ABC234.zip");
    expect(puts[0]?.bytes).toBe(bundle().length);
    const stored = JSON.stringify(puts[0]?.options);
    expect(stored).not.toContain("203.0.113.9");
    expect(stored).not.toContain("Mozilla");
    expect(puts[0]?.options).toEqual({
      httpMetadata: { contentType: "application/zip" },
      customMetadata: { consent: "v2.0.0" },
    });
  });

  test("sending again replaces the same object: one copy per code", async () => {
    const { e, puts } = env();
    await handleUpload(req(bundle()), e, DECKS);
    await handleUpload(req(bundle()), e, DECKS);
    expect(new Set(puts.map((p) => p.key)).size).toBe(1);
  });

  test("responses are never cached and carry no cookies", async () => {
    const res = await handleUpload(req(bundle()), env().e, DECKS);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  test("only POST", async () => {
    const res = await handleUpload(req(null, {}, "GET"), env().e, DECKS);
    expect(res.status).toBe(405);
    expect(res.headers.get("allow")).toBe("POST");
  });

  test("only from the page's own origin", async () => {
    const { e, puts } = env();
    expect((await handleUpload(req(bundle(), { origin: "https://evil.example" }), e, DECKS)).status).toBe(403);
    expect((await handleUpload(req(bundle(), { origin: "" }), e, DECKS)).status).toBe(403);
    expect(puts).toHaveLength(0);
  });

  test("only a zip", async () => {
    const res = await handleUpload(req(bundle(), { "content-type": "text/plain" }), env().e, DECKS);
    expect(res.status).toBe(415);
  });

  test("refuses a declared size over the cap without reading the body", async () => {
    const { e, puts } = env();
    const res = await handleUpload(req(bundle(), { "content-length": String(MAX_BYTES + 1) }), e, DECKS);
    expect(res.status).toBe(413);
    expect(puts).toHaveLength(0);
  });

  test("refuses a body without a declared length", async () => {
    const r = new Request(`${ORIGIN}${UPLOAD_PATH}`, {
      method: "POST",
      headers: { origin: ORIGIN, "content-type": "application/zip", "x-bundle-name": NAME },
      body: new ReadableStream({
        start(c) {
          c.enqueue(bundle());
          c.close();
        },
      }),
    });
    expect((await handleUpload(r, env().e, DECKS)).status).toBe(411);
  });

  test("refuses a body longer than it declared", async () => {
    const b = bundle();
    const r = new Request(`${ORIGIN}${UPLOAD_PATH}`, {
      method: "POST",
      headers: { origin: ORIGIN, "content-type": "application/zip", "x-bundle-name": NAME, "content-length": "10" },
      body: new ReadableStream({
        start(c) {
          c.enqueue(b);
          c.close();
        },
      }),
    });
    expect((await handleUpload(r, env().e, DECKS)).status).toBe(400);
  });

  test("rate-limited: 429, nothing stored, and the limiter's key is the address only, never stored", async () => {
    const { e, puts, keys } = env({ limited: true });
    const res = await handleUpload(req(bundle()), e, DECKS);
    expect(res.status).toBe(429);
    expect(puts).toHaveLength(0);
    expect(keys).toEqual(["upload:203.0.113.9"]);
  });

  test("a bundle the checks refuse is not stored, and says why", async () => {
    const { e, puts } = env();
    const res = await handleUpload(
      req(bundle(session({ consent: { version: "v1.0.1", agreed_at: "2026-12-14T00:00:01Z" } }))),
      e,
      DECKS,
    );
    expect(res.status).toBe(403);
    expect((await res.json()).ok).toBe(false);
    expect(puts).toHaveLength(0);
  });

  test("storage failing is a 503 the kit can retry", async () => {
    const res = await handleUpload(req(bundle()), env({ failPut: true }).e, DECKS);
    expect(res.status).toBe(503);
  });
});
