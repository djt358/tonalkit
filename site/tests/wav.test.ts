import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parseWav, WavError } from "../src/audio/wav";

function wav(opts: {
  format: number;
  bits: number;
  channels: number;
  rate: number;
  data: ArrayBuffer;
  extensible?: number;
}) {
  const fmtSize = opts.extensible === undefined ? 16 : 40;
  const buf = new ArrayBuffer(12 + 8 + fmtSize + 8 + opts.data.byteLength + 8);
  const v = new DataView(buf);
  const tag = (at: number, s: string) => {
    for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i));
  };
  tag(0, "RIFF");
  v.setUint32(4, buf.byteLength - 8, true);
  tag(8, "WAVE");
  // an unrelated chunk first, as real files have
  tag(12, "LIST");
  v.setUint32(16, 0, true);
  let at = 20;
  tag(at, "fmt ");
  v.setUint32(at + 4, fmtSize, true);
  v.setUint16(at + 8, opts.format, true);
  v.setUint16(at + 10, opts.channels, true);
  v.setUint32(at + 12, opts.rate, true);
  v.setUint32(at + 16, (opts.rate * opts.channels * opts.bits) / 8, true);
  v.setUint16(at + 20, (opts.channels * opts.bits) / 8, true);
  v.setUint16(at + 22, opts.bits, true);
  if (opts.extensible !== undefined) {
    v.setUint16(at + 24, 22, true);
    v.setUint16(at + 32, opts.extensible, true);
  }
  at += 8 + fmtSize;
  tag(at, "data");
  v.setUint32(at + 4, opts.data.byteLength, true);
  new Uint8Array(buf, at + 8).set(new Uint8Array(opts.data));
  return buf.slice(0, at + 8 + opts.data.byteLength);
}

describe("parseWav", () => {
  test("16-bit PCM mono to floats in -1..1", () => {
    const data = new Int16Array([0, 16384, -32768, 32767]).buffer;
    const { samples, rate } = parseWav(wav({ format: 1, bits: 16, channels: 1, rate: 48000, data }));
    expect(rate).toBe(48000);
    expect([...samples]).toEqual([0, 0.5, -1, 32767 / 32768]);
  });

  test("32-bit float mono", () => {
    const data = new Float32Array([0.25, -0.5]).buffer;
    const { samples, rate } = parseWav(wav({ format: 3, bits: 32, channels: 1, rate: 16000, data }));
    expect(rate).toBe(16000);
    expect([...samples]).toEqual([0.25, -0.5]);
  });

  test("WAVE_FORMAT_EXTENSIBLE float", () => {
    const data = new Float32Array([0.125]).buffer;
    const { samples } = parseWav(wav({ format: 0xfffe, bits: 32, channels: 1, rate: 16000, data, extensible: 3 }));
    expect([...samples]).toEqual([0.125]);
  });

  test("stereo is mixed to mono", () => {
    const data = new Int16Array([16384, 0, -16384, -16384]).buffer;
    const { samples } = parseWav(wav({ format: 1, bits: 16, channels: 2, rate: 44100, data }));
    expect([...samples]).toEqual([0.25, -0.5]);
  });

  test("the shared fixture: 16 kHz, about 1.33 s", () => {
    const file = readFileSync(join(import.meta.dir, "../../fixtures/spoken-413.wav"));
    const { samples, rate } = parseWav(file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength));
    expect(rate).toBe(16000);
    expect(samples.length / rate).toBeCloseTo(1.33, 1);
  });

  test("rejects what it can't read", () => {
    expect(() => parseWav(new ArrayBuffer(4))).toThrow(WavError);
    const data = new Uint8Array([1, 2]).buffer;
    expect(() => parseWav(wav({ format: 1, bits: 8, channels: 1, rate: 8000, data }))).toThrow(WavError);
    expect(() => parseWav(wav({ format: 2, bits: 16, channels: 1, rate: 8000, data }))).toThrow(WavError);
    const bytes = new Uint8Array(wav({ format: 1, bits: 16, channels: 1, rate: 8000, data }));
    bytes.set([0x52, 0x49, 0x46, 0x58]); // "RIFX"
    expect(() => parseWav(bytes.buffer)).toThrow(WavError);
  });
});
