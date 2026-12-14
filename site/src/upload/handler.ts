// POST /contribute/upload (R131): a volunteer's bundle into the private R2 bucket. Same origin
// only, a zip with a declared length under MAX_BYTES, rate-limited per address in memory (the
// address is the limiter's key and is never stored or logged), checked by checkBundle, then
// stored as quarantine/<deck>/<code>.zip until the team reviews it: sending again replaces it. Nothing about the sender is
// stored with it; the only metadata is the consent version the speaker agreed to.
import { checkBundle, type KnownDeck, MAX_BYTES, parseBundleName } from "./bundle";
import { KNOWN_DECKS } from "./known-decks";

/** The subset of the R2 and rate-limit bindings used here (so the tests need no runtime). */
export interface UploadEnv {
  UPLOADS: {
    put(
      key: string,
      value: Uint8Array,
      options: { httpMetadata: { contentType: string }; customMetadata: Record<string, string> },
    ): Promise<unknown>;
  };
  UPLOAD_LIMIT: { limit(options: { key: string }): Promise<{ success: boolean }> };
}

function reply(status: number, body: Record<string, unknown>, extra: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store", ...extra },
  });
}
const no = (status: number, reason: string, extra?: Record<string, string>) =>
  reply(status, { ok: false, reason }, extra);

/** Reads at most `max` bytes; null if the body is longer. */
async function readCapped(body: ReadableStream<Uint8Array> | null, max: number): Promise<Uint8Array | null> {
  const out = new Uint8Array(max);
  let at = 0;
  if (!body) return out.subarray(0, 0);
  const reader = body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return out.subarray(0, at);
    if (at + value.length > max) {
      await reader.cancel();
      return null;
    }
    out.set(value, at);
    at += value.length;
  }
}

export async function handleUpload(
  request: Request,
  env: UploadEnv,
  decks: Readonly<Record<string, KnownDeck>> = KNOWN_DECKS,
): Promise<Response> {
  if (request.method !== "POST") return no(405, "POST only", { allow: "POST" });
  if (request.headers.get("origin") !== new URL(request.url).origin) return no(403, "same origin only");
  if (request.headers.get("content-type") !== "application/zip") return no(415, "a zip only");
  const declared = request.headers.get("content-length");
  if (declared === null || !/^\d+$/.test(declared)) return no(411, "length required");
  const length = Number(declared);
  if (length > MAX_BYTES) return no(413, "too large");
  const name = request.headers.get("x-bundle-name") ?? "";
  if (!parseBundleName(name)) return no(400, "not a kit bundle name");

  const address = request.headers.get("cf-connecting-ip") ?? "unknown";
  const { success } = await env.UPLOAD_LIMIT.limit({ key: `upload:${address}` });
  if (!success) return no(429, "too many uploads; try again in a minute", { "retry-after": "60" });

  const bytes = await readCapped(request.body, length);
  if (bytes === null || bytes.length !== length) return no(400, "the body doesn't match its length");
  const check = checkBundle(bytes, name, decks);
  if (!check.ok) return no(check.status, check.reason);
  try {
    await env.UPLOADS.put(check.key, bytes, {
      httpMetadata: { contentType: "application/zip" },
      customMetadata: { consent: check.consent },
    });
  } catch {
    return no(503, "storage unavailable; try again");
  }
  return reply(201, { ok: true, code: parseBundleName(name)?.code });
}
