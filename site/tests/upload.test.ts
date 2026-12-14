import { describe, expect, test } from "bun:test";
import {
  checkBundle,
  consentAllowsUpload,
  firstEntry,
  MAX_BYTES,
  parseBundleName,
  UPLOAD_PATH,
} from "../src/upload/bundle";
import { handleUpload, type UploadEnv } from "../src/upload/handler";

// A stored zip as the kit writes it (kit/app/zip.js): local headers, then the central directory.
// Only what the server reads matters: the first local header and its data.
function zip(entries: Array<{ name: string; data: Uint8Array }>): Uint8Array {
  const parts: Uint8Array[] = [];
  for (const e of entries) {
    const name = new TextEncoder().encode(e.name);
    const h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true);
    h.setUint16(4, 20, true);
    h.setUint16(8, 0, true); // stored
    h.setUint32(18, e.data.length, true);
    h.setUint32(22, e.data.length, true);
    h.setUint16(26, name.length, true);
    parts.push(new Uint8Array(h.buffer), name, e.data);
  }
  parts.push(new Uint8Array([0x50, 0x4b, 0x05, 0x06, ...new Array(18).fill(0)]));
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

const enc = (o: unknown) => new TextEncoder().encode(JSON.stringify(o));
const session = (over: Record<string, unknown> = {}) => ({
  schema: "tonekit.session.v1",
  deck: { id: "s05-v1", sha256: "ab" },
  session: "ABC234",
  consent: { version: "v2", agreed_at: "2026-12-14T00:00:00Z" },
  ...over,
});
const bundle = (s: unknown = session()) =>
  zip([
    { name: "session.json", data: enc(s) },
    { name: "clips/c1.wav", data: new Uint8Array([82, 73, 70, 70]) },
  ]);
const NAME = "tonekit-s05-v1-ABC234.zip";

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

describe("firstEntry", () => {
  test("returns the first stored entry's name and bytes", () => {
    const e = firstEntry(bundle());
    expect(e?.name).toBe("session.json");
    expect(JSON.parse(new TextDecoder().decode(e?.data))).toEqual(session());
  });

  test("null for something that isn't a zip", () => {
    expect(firstEntry(new Uint8Array([1, 2, 3]))).toBeNull();
    expect(firstEntry(new TextEncoder().encode("PK not really a zip, just text that starts with PK"))).toBeNull();
  });

  test("null for a compressed first entry: the kit only writes stored ones", () => {
    const b = bundle();
    new DataView(b.buffer).setUint16(8, 8, true);
    expect(firstEntry(b)).toBeNull();
  });

  test("null when the sizes run past the end", () => {
    const b = bundle();
    new DataView(b.buffer).setUint32(18, 1e9, true);
    new DataView(b.buffer).setUint32(22, 1e9, true);
    expect(firstEntry(b)).toBeNull();
    expect(firstEntry(b.slice(0, 20))).toBeNull();
  });
});

describe("checkBundle", () => {
  test("accepts the kit's bundle and files it by deck and code", () => {
    expect(checkBundle(bundle(), NAME)).toEqual({ ok: true, key: "inbox/s05-v1/ABC234.zip", consent: "v2" });
  });

  test("refuses a bad name", () => {
    expect(checkBundle(bundle(), "x.zip")).toMatchObject({ ok: false, status: 400 });
  });

  test("refuses a file whose first entry isn't session.json", () => {
    const b = zip([{ name: "clips/c1.wav", data: new Uint8Array([1]) }]);
    expect(checkBundle(b, NAME)).toMatchObject({ ok: false, status: 400 });
  });

  test("refuses session.json that isn't JSON or isn't the kit's schema", () => {
    const notJson = zip([{ name: "session.json", data: new TextEncoder().encode("{nope") }]);
    expect(checkBundle(notJson, NAME)).toMatchObject({ ok: false, status: 400 });
    expect(checkBundle(bundle(session({ schema: "other" })), NAME)).toMatchObject({ ok: false, status: 400 });
    expect(checkBundle(bundle([1, 2]), NAME)).toMatchObject({ ok: false, status: 400 });
  });

  test("refuses a name that doesn't match the session inside", () => {
    expect(checkBundle(bundle(session({ session: "XYZ234" })), NAME)).toMatchObject({ ok: false, status: 400 });
    expect(checkBundle(bundle(session({ deck: { id: "s06-v1", sha256: "ab" } })), NAME)).toMatchObject({
      ok: false,
      status: 400,
    });
  });

  test("refuses a session agreed under a consent that didn't cover upload", () => {
    const r = checkBundle(bundle(session({ consent: { version: "v1.0.1", agreed_at: "x" } })), NAME);
    expect(r).toMatchObject({ ok: false, status: 403 });
    expect(checkBundle(bundle(session({ consent: undefined })), NAME)).toMatchObject({ ok: false, status: 403 });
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
  test("stores the bundle under inbox/<deck>/<code>.zip with nothing about the sender", async () => {
    const { e, puts } = env();
    const res = await handleUpload(req(bundle()), e);
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ ok: true, code: "ABC234" });
    expect(puts).toHaveLength(1);
    expect(puts[0]?.key).toBe("inbox/s05-v1/ABC234.zip");
    expect(puts[0]?.bytes).toBe(bundle().length);
    const stored = JSON.stringify(puts[0]?.options);
    expect(stored).not.toContain("203.0.113.9");
    expect(stored).not.toContain("Mozilla");
    expect(puts[0]?.options).toEqual({
      httpMetadata: { contentType: "application/zip" },
      customMetadata: { consent: "v2" },
    });
  });

  test("sending again replaces the same object: one copy per code", async () => {
    const { e, puts } = env();
    await handleUpload(req(bundle()), e);
    await handleUpload(req(bundle()), e);
    expect(new Set(puts.map((p) => p.key)).size).toBe(1);
  });

  test("responses are never cached and carry no cookies", async () => {
    const res = await handleUpload(req(bundle()), env().e);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  test("only POST", async () => {
    const res = await handleUpload(req(null, {}, "GET"), env().e);
    expect(res.status).toBe(405);
    expect(res.headers.get("allow")).toBe("POST");
  });

  test("only from the page's own origin", async () => {
    const { e, puts } = env();
    expect((await handleUpload(req(bundle(), { origin: "https://evil.example" }), e)).status).toBe(403);
    expect((await handleUpload(req(bundle(), { origin: "" }), e)).status).toBe(403);
    expect(puts).toHaveLength(0);
  });

  test("only a zip", async () => {
    const res = await handleUpload(req(bundle(), { "content-type": "text/plain" }), env().e);
    expect(res.status).toBe(415);
  });

  test("refuses a declared size over the cap without reading the body", async () => {
    const { e, puts } = env();
    const res = await handleUpload(req(bundle(), { "content-length": String(MAX_BYTES + 1) }), e);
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
    expect((await handleUpload(r, env().e)).status).toBe(411);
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
    expect((await handleUpload(r, env().e)).status).toBe(400);
  });

  test("rate-limited: 429, nothing stored, and the limiter's key is the address only, never stored", async () => {
    const { e, puts, keys } = env({ limited: true });
    const res = await handleUpload(req(bundle()), e);
    expect(res.status).toBe(429);
    expect(puts).toHaveLength(0);
    expect(keys).toEqual(["upload:203.0.113.9"]);
  });

  test("a bundle the checks refuse is not stored, and says why", async () => {
    const { e, puts } = env();
    const res = await handleUpload(req(bundle(session({ consent: { version: "v1.0.1" } }))), e);
    expect(res.status).toBe(403);
    expect((await res.json()).ok).toBe(false);
    expect(puts).toHaveLength(0);
  });

  test("storage failing is a 503 the kit can retry", async () => {
    const res = await handleUpload(req(bundle()), env({ failPut: true }).e);
    expect(res.status).toBe(503);
  });
});
