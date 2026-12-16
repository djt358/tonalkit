// Builds bundles the way the kit does (kit/app/export.js, zip.js, wav.js), for the upload tests.
import type { KnownDeck } from "../../src/upload/bundle";

export const DECK: KnownDeck = {
  id: "s05-v1",
  lect: "cmn",
  sha256: "a".repeat(64),
  cards: ["r01", "r02", "r03", "g01-c"],
};
/** R143: a Yoruba deck, to check its speakers' answers against Yoruba's options. */
export const YOR_DECK: KnownDeck = { id: "yor-v1", lect: "yor", sha256: "b".repeat(64), cards: ["r01", "m01-a"] };
export const DECKS: Record<string, KnownDeck> = { [DECK.id]: DECK, [YOR_DECK.id]: YOR_DECK };
export const CODE = "ABC234";
export const NAME = `tonekit-${DECK.id}-${CODE}.zip`;

/** A canonical 16 kHz mono 16-bit WAV of a sine at `amp` for `seconds`. */
export function wav(seconds = 0.5, amp = 0.3, opts: { rate?: number; channels?: number; bits?: number } = {}) {
  const rate = opts.rate ?? 16000;
  const channels = opts.channels ?? 1;
  const bits = opts.bits ?? 16;
  const n = Math.round(seconds * rate);
  const dataBytes = n * channels * (bits / 8);
  const b = new Uint8Array(44 + dataBytes);
  const v = new DataView(b.buffer);
  const ascii = (at: number, s: string) => {
    for (let i = 0; i < s.length; i++) b[at + i] = s.charCodeAt(i);
  };
  ascii(0, "RIFF");
  v.setUint32(4, 36 + dataBytes, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, channels, true);
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * channels * (bits / 8), true);
  v.setUint16(32, channels * (bits / 8), true);
  v.setUint16(34, bits, true);
  ascii(36, "data");
  v.setUint32(40, dataBytes, true);
  if (bits === 16)
    for (let i = 0; i < n * channels; i++)
      v.setInt16(44 + 2 * i, Math.round(amp * 32767 * Math.sin((2 * Math.PI * 220 * i) / rate)), true);
  return b;
}

export interface Entry {
  name: string;
  data: Uint8Array;
  method?: number;
}

/** A stored zip: local headers, central directory, end record. */
export function zip(entries: Entry[]): Uint8Array {
  const enc = new TextEncoder();
  const parts: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  for (const e of entries) {
    const name = enc.encode(e.name);
    const h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true);
    h.setUint16(4, 20, true);
    h.setUint16(8, e.method ?? 0, true);
    h.setUint32(18, e.data.length, true);
    h.setUint32(22, e.data.length, true);
    h.setUint16(26, name.length, true);
    parts.push(new Uint8Array(h.buffer), name, e.data);
    const c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true);
    c.setUint16(10, e.method ?? 0, true);
    c.setUint32(20, e.data.length, true);
    c.setUint32(24, e.data.length, true);
    c.setUint16(28, name.length, true);
    c.setUint32(42, offset, true);
    central.push(new Uint8Array(c.buffer), name);
    offset += 30 + name.length + e.data.length;
  }
  const cdSize = central.reduce((n, p) => n + p.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, entries.length, true);
  end.setUint16(10, entries.length, true);
  end.setUint32(12, cdSize, true);
  end.setUint32(16, offset, true);
  const all = [...parts, ...central, new Uint8Array(end.buffer)];
  const out = new Uint8Array(all.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of all) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

/** Peak of a WAV made by `wav`, as the kit rounds it. */
const peakOf = (amp: number) => Math.round(amp * 1e4) / 1e4;

export function session(over: Record<string, unknown> = {}, clips = [{ card: "r01", seconds: 0.5, amp: 0.3 }]) {
  return {
    schema: "tonekit.session.v1",
    deck: { id: DECK.id, sha256: DECK.sha256 },
    session: CODE,
    started_at: "2026-12-14T00:00:00Z",
    finished_at: "2026-12-14T00:20:00Z",
    consent: { version: "v2.0.0", agreed_at: "2026-12-14T00:00:01Z" },
    speaker: { background: "native", grew_up_hearing: "mainland", reading: "hanzi", script: "simplified" },
    device: {
      user_agent: "Mozilla/5.0",
      input_sample_rate: 48000,
      constraints: { echoCancellation: false, noiseSuppression: null, autoGainControl: null },
    },
    clips: clips.map((c) => ({
      card: c.card,
      file: `clips/${c.card}.wav`,
      takes: 1,
      duration_s: Math.round(c.seconds * 1000) / 1000,
      peak: peakOf(c.amp),
    })),
    skipped: ["r02", "r03", "g01-c"].filter((id) => !clips.some((c) => c.card === id)),
    ...over,
  };
}

const json = (o: unknown) => new TextEncoder().encode(JSON.stringify(o, null, 2));

/** A bundle as the kit makes it; `clips` are the takes, `extra` more entries at the end. */
export function bundle(
  s: unknown = session(),
  clips = [{ card: "r01", seconds: 0.5, amp: 0.3 }],
  extra: Entry[] = [],
): Uint8Array {
  return zip([
    { name: "session.json", data: json(s) },
    ...clips.map((c) => ({ name: `clips/${c.card}.wav`, data: wav(c.seconds, c.amp) })),
    ...extra,
  ]);
}
