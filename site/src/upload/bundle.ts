// Checks a volunteer's bundle before it is stored (R131). Pure: no I/O. The kit writes a stored
// (uncompressed) zip whose first entry is session.json (kit/app/export.js, kit/app/zip.js), named
// tonekit-<deck id>-<code>.zip. The server reads only that first entry: enough to refuse a file
// that isn't the kit's, a name that doesn't match its session, and a session whose speaker agreed
// to a consent (v1) that never mentioned sending to a server.

/** Where the kit sends a bundle. */
export const UPLOAD_PATH = "/contribute/upload";
/** A full deck is ~70 clips of 16 kHz mono, a few MB; this leaves room and caps abuse. */
export const MAX_BYTES = 40 * 1024 * 1024;
/** kit/app/session.js CODE_ALPHABET, six characters. */
const NAME_RE = /^tonekit-([a-z0-9][a-z0-9-]{0,39})-([ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6})\.zip$/;
const SCHEMA = "tonekit.session.v1";

export type Check = { ok: true; key: string; consent: string } | { ok: false; status: 400 | 403; reason: string };

export function parseBundleName(name: string): { deck: string; code: string } | null {
  const m = NAME_RE.exec(name);
  return m?.[1] && m[2] ? { deck: m[1], code: m[2] } : null;
}

/** Whether a consent version (`vMAJOR[.x...]`) is v2 or later: the first to cover upload. */
export function consentAllowsUpload(version: string): boolean {
  const m = /^v(\d+)(?:\.\d+)*$/.exec(version);
  return m?.[1] !== undefined && Number(m[1]) >= 2;
}

/** The first entry of a zip, if it is stored and wholly inside the bytes. */
export function firstEntry(bytes: Uint8Array): { name: string; data: Uint8Array } | null {
  if (bytes.length < 30) return null;
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (v.getUint32(0, true) !== 0x04034b50) return null;
  if (v.getUint16(8, true) !== 0) return null;
  const size = v.getUint32(18, true);
  if (v.getUint32(22, true) !== size) return null;
  const nameLen = v.getUint16(26, true);
  const extraLen = v.getUint16(28, true);
  const start = 30 + nameLen + extraLen;
  if (start + size > bytes.length) return null;
  return {
    name: new TextDecoder().decode(bytes.subarray(30, 30 + nameLen)),
    data: bytes.subarray(start, start + size),
  };
}

const bad = (reason: string): Check => ({ ok: false, status: 400, reason });

export function checkBundle(bytes: Uint8Array, name: string): Check {
  const parsed = parseBundleName(name);
  if (!parsed) return bad("not a kit bundle name");
  const entry = firstEntry(bytes);
  if (entry?.name !== "session.json") return bad("not a kit bundle");
  let s: unknown;
  try {
    s = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(entry.data));
  } catch {
    return bad("session.json is not JSON");
  }
  if (typeof s !== "object" || s === null || Array.isArray(s)) return bad("session.json is not an object");
  const o = s as { schema?: unknown; session?: unknown; deck?: { id?: unknown }; consent?: { version?: unknown } };
  if (o.schema !== SCHEMA) return bad("unknown session schema");
  if (o.session !== parsed.code || o.deck?.id !== parsed.deck) return bad("the name doesn't match the session");
  const version = o.consent?.version;
  if (typeof version !== "string" || !consentAllowsUpload(version))
    return { ok: false, status: 403, reason: "this session's consent doesn't cover sending to us this way" };
  return { ok: true, key: `inbox/${parsed.deck}/${parsed.code}.zip`, consent: version };
}
