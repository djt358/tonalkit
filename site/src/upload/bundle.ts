// Checks a volunteer's bundle before it is stored (R131). Pure: no I/O. A bundle is stored only
// when it is, in every detail the kit controls, what the kit makes (kit/app/export.js, zip.js,
// wav.js): a stored zip of session.json then clips/<card>.wav, named tonekit-<deck>-<code>.zip;
// session.json in the contract's shape (kit/schema/session.schema.json) for a deck we published,
// byte for byte, agreed under consent v2 or later; every clip 16 kHz mono 16-bit PCM, not
// silent, within the kit's lengths, and matching what session.json says about it. Anything else
// is refused, so what lands in the bucket is a volunteer's good-faith session, not just a file.

/** Where the kit sends a bundle. */
export const UPLOAD_PATH = "/contribute/upload";
/** A full deck is ~70 clips of 16 kHz mono, a few MB; this leaves room and caps abuse. */
export const MAX_BYTES = 40 * 1024 * 1024;
/** No deck has this many cards; a zip with more entries is refused before reading them. */
const MAX_ENTRIES = 400;
const RATE = 16000;
/** The kit keeps takes up to 30 s (kit/app/cards.js MAX_TAKE_S); trimmed clips are shorter. */
const MIN_CLIP_S = 0.05;
const MAX_CLIP_S = 30.5;
/** -60 dBFS: the kit refuses takes whose loudest 50 ms is under -55 dBFS (kit/app/silence.js). */
const SILENT_PEAK = 0.001;
const DURATION_SLACK_S = 0.002;
const PEAK_SLACK = 0.005;
/** kit/app/session.js CODE_ALPHABET, six characters. */
const NAME_RE = /^tonekit-([a-z0-9][a-z0-9-]{0,39})-([ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6})\.zip$/;
const SCHEMA = "tonekit.session.v1";
const TOP_FIELDS = new Set([
  "schema",
  "deck",
  "session",
  "started_at",
  "finished_at",
  "consent",
  "speaker",
  "device",
  "clips",
  "skipped",
]);
const CLIP_FIELDS = new Set(["card", "file", "takes", "duration_s", "peak"]);
const DEVICE_FIELDS = new Set(["user_agent", "input_sample_rate", "constraints"]);
/** The session enums (kit/schema/session.schema.json SpeakerInfo): taps on fixed options only.
 * R141: per language, as the kit offers them (kit/app/lects.js); a Yoruba deck's cards are always
 * tone-marked Latin script, so those two answers are fixed. */
const SPEAKER_FIELDS = new Set(["background", "grew_up_hearing", "reading", "script"]);
const SPEAKER: Readonly<Record<string, Readonly<Record<string, readonly string[]>>>> = {
  cmn: {
    background: ["native", "heritage", "learner", "prefer_not"],
    grew_up_hearing: ["mainland", "taiwan", "singapore_malaysia", "hong_kong_macau", "other", "prefer_not"],
    reading: ["hanzi", "hanzi+pinyin"],
    script: ["simplified", "traditional"],
  },
  yor: {
    background: ["native", "heritage", "learner", "prefer_not"],
    grew_up_hearing: ["nigeria", "benin_togo", "other", "prefer_not"],
    reading: ["tone_marks"],
    script: ["latin"],
  },
};

/** A deck volunteers may record: its id, its language, the sha256 of its published JSON, its
 * approved cards. */
export interface KnownDeck {
  id: string;
  lect: string;
  sha256: string;
  cards: readonly string[];
}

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

/** The entries of a stored zip, in order, if the bytes are exactly local entries, a central
 * directory and an end record (as kit/app/zip.js writes them); else null. */
export function readZip(bytes: Uint8Array): Array<{ name: string; data: Uint8Array }> | null {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const entries: Array<{ name: string; data: Uint8Array }> = [];
  let at = 0;
  while (at + 4 <= bytes.length && v.getUint32(at, true) === 0x04034b50) {
    if (at + 30 > bytes.length || entries.length >= MAX_ENTRIES) return null;
    if (v.getUint16(at + 8, true) !== 0) return null; // stored only
    const size = v.getUint32(at + 18, true);
    if (v.getUint32(at + 22, true) !== size) return null;
    const nameLen = v.getUint16(at + 26, true);
    const start = at + 30 + nameLen + v.getUint16(at + 28, true);
    if (start + size > bytes.length) return null;
    let name: string;
    try {
      name = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(at + 30, at + 30 + nameLen));
    } catch {
      return null;
    }
    entries.push({ name, data: bytes.subarray(start, start + size) });
    at = start + size;
  }
  if (entries.length === 0 || at + 4 > bytes.length || v.getUint32(at, true) !== 0x02014b50) return null;
  // The end record closes the file: 22 bytes, no comment, nothing after it.
  const end = bytes.length - 22;
  if (end < at || v.getUint32(end, true) !== 0x06054b50) return null;
  if (v.getUint16(end + 10, true) !== entries.length || v.getUint16(end + 20, true) !== 0) return null;
  return entries;
}

/** A canonical 44-byte-header PCM WAV's format, length and peak (0..1); null if not one. */
export function readWav(
  b: Uint8Array,
): { rate: number; channels: number; bits: number; duration_s: number; peak: number } | null {
  if (b.length < 44) return null;
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  const tag = (at: number) => String.fromCharCode(b[at] ?? 0, b[at + 1] ?? 0, b[at + 2] ?? 0, b[at + 3] ?? 0);
  if (tag(0) !== "RIFF" || tag(8) !== "WAVE" || tag(12) !== "fmt " || tag(36) !== "data") return null;
  if (v.getUint32(16, true) !== 16 || v.getUint16(20, true) !== 1) return null;
  const channels = v.getUint16(22, true);
  const rate = v.getUint32(24, true);
  const bits = v.getUint16(34, true);
  const dataBytes = v.getUint32(40, true);
  if (dataBytes !== b.length - 44 || v.getUint32(4, true) !== 36 + dataBytes) return null;
  const frame = channels * (bits / 8);
  if (!Number.isInteger(frame) || frame === 0 || dataBytes % frame !== 0) return null;
  let peak = 0;
  if (bits === 16) for (let i = 44; i + 1 < b.length; i += 2) peak = Math.max(peak, Math.abs(v.getInt16(i, true)));
  return { rate, channels, bits, duration_s: dataBytes / frame / rate, peak: peak / 32768 };
}

const bad = (reason: string): Check => ({ ok: false, status: 400, reason });
const isObject = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const extra = (o: Record<string, unknown>, allowed: Set<string>) => Object.keys(o).find((k) => !allowed.has(k));

export function checkBundle(bytes: Uint8Array, name: string, decks: Readonly<Record<string, KnownDeck>>): Check {
  const parsed = parseBundleName(name);
  if (!parsed) return bad("not a kit bundle name");
  const entries = readZip(bytes);
  if (!entries || entries[0]?.name !== "session.json") return bad("not a kit bundle");

  let s: unknown;
  try {
    s = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(entries[0].data));
  } catch {
    return bad("session.json is not JSON");
  }
  if (!isObject(s)) return bad("session.json is not an object");
  if (s.schema !== SCHEMA) return bad("unknown session schema");
  const field = extra(s, TOP_FIELDS);
  if (field) return bad(`unexpected field ${field}`);
  const deckRef = isObject(s.deck) ? s.deck : {};
  if (s.session !== parsed.code || deckRef.id !== parsed.deck) return bad("the name doesn't match the session");
  const consent = isObject(s.consent) ? s.consent.version : undefined;
  if (typeof consent !== "string" || !consentAllowsUpload(consent))
    return { ok: false, status: 403, reason: "this session's consent doesn't cover sending to us this way" };
  const speaker = isObject(s.speaker) ? s.speaker : null;
  if (!speaker || extra(speaker, SPEAKER_FIELDS)) return bad("speaker: unexpected field");
  if (!isObject(s.device) || extra(s.device, DEVICE_FIELDS)) return bad("device: unexpected field");
  const deck = Object.hasOwn(decks, parsed.deck) ? decks[parsed.deck] : undefined;
  if (!deck) return bad("not a deck volunteers record");
  if (deckRef.sha256 !== deck.sha256) return bad("not the deck we published");
  const options = Object.hasOwn(SPEAKER, deck.lect) ? SPEAKER[deck.lect] : undefined;
  if (!options) return bad("not a language volunteers record");
  for (const k of SPEAKER_FIELDS) if (!options[k]?.includes(speaker[k] as string)) return bad(`speaker: bad ${k}`);
  const cards = new Set(deck.cards);

  if (!Array.isArray(s.clips) || s.clips.length === 0) return bad("no clips");
  const expected = new Map<string, { duration_s: number; peak: number }>();
  for (const c of s.clips) {
    if (!isObject(c)) return bad("a clip is not an object");
    const f = extra(c, CLIP_FIELDS);
    if (f) return bad(`unexpected field ${f} in a clip`);
    if (typeof c.card !== "string" || !cards.has(c.card)) return bad("a clip for a card the deck doesn't have");
    if (c.file !== `clips/${c.card}.wav`) return bad(`clip ${c.card}: unexpected file name`);
    if (expected.has(c.file)) return bad(`clip ${c.card} listed twice`);
    if (!Number.isInteger(c.takes) || (c.takes as number) < 1) return bad(`clip ${c.card}: bad takes`);
    if (typeof c.duration_s !== "number" || !(c.duration_s > 0)) return bad(`clip ${c.card}: bad duration`);
    if (typeof c.peak !== "number" || !(c.peak >= 0 && c.peak <= 1)) return bad(`clip ${c.card}: bad peak`);
    expected.set(c.file, { duration_s: c.duration_s, peak: c.peak });
  }
  const skipped = s.skipped ?? [];
  if (!Array.isArray(skipped)) return bad("skipped is not a list");
  for (const id of skipped)
    if (typeof id !== "string" || !cards.has(id) || expected.has(`clips/${id}.wav`))
      return bad("skipped names a card that wasn't skipped");

  const seen = new Set<string>();
  for (const e of entries.slice(1)) {
    const want = expected.get(e.name);
    if (!want || seen.has(e.name)) return bad(`unexpected file ${e.name}`);
    seen.add(e.name);
    const w = readWav(e.data);
    if (!w || w.rate !== RATE || w.channels !== 1 || w.bits !== 16) return bad(`${e.name}: not the kit's audio`);
    if (w.duration_s < MIN_CLIP_S || w.duration_s > MAX_CLIP_S) return bad(`${e.name}: length out of range`);
    if (w.peak < SILENT_PEAK) return bad(`${e.name}: silent`);
    if (Math.abs(w.duration_s - want.duration_s) > DURATION_SLACK_S || Math.abs(w.peak - want.peak) > PEAK_SLACK)
      return bad(`${e.name}: doesn't match session.json`);
  }
  if (seen.size !== expected.size) return bad("a listed clip is missing");
  return { ok: true, key: `quarantine/${parsed.deck}/${parsed.code}.zip`, consent };
}
