// Reads the bundled sample WAVs (16-bit PCM or 32-bit float, any rate, any channel count) to
// mono floats, so a sample takes the same resample-and-analyse path as the microphone.

export class WavError extends Error {
  override name = "WavError";
}

export interface Pcm {
  samples: Float32Array;
  rate: number;
}

const PCM = 1;
const FLOAT = 3;
const EXTENSIBLE = 0xfffe;

export function parseWav(buffer: ArrayBuffer): Pcm {
  const v = new DataView(buffer);
  const tag = (at: number) =>
    String.fromCharCode(v.getUint8(at), v.getUint8(at + 1), v.getUint8(at + 2), v.getUint8(at + 3));
  if (buffer.byteLength < 12 || tag(0) !== "RIFF" || tag(8) !== "WAVE") throw new WavError("not a RIFF WAVE file");
  let fmt: { format: number; channels: number; rate: number; bits: number } | null = null;
  for (let at = 12; at + 8 <= buffer.byteLength; ) {
    const id = tag(at);
    const size = v.getUint32(at + 4, true);
    const body = at + 8;
    if (id === "fmt ") {
      let format = v.getUint16(body, true);
      if (format === EXTENSIBLE && size >= 26) format = v.getUint16(body + 24, true);
      fmt = {
        format,
        channels: v.getUint16(body + 2, true),
        rate: v.getUint32(body + 4, true),
        bits: v.getUint16(body + 14, true),
      };
    } else if (id === "data") {
      if (!fmt) throw new WavError("data before fmt");
      return decode(v, body, Math.min(size, buffer.byteLength - body), fmt);
    }
    at = body + size + (size & 1);
  }
  throw new WavError("no data chunk");
}

function decode(
  v: DataView,
  start: number,
  size: number,
  f: { format: number; channels: number; rate: number; bits: number },
): Pcm {
  const float = f.format === FLOAT && f.bits === 32;
  const int16 = f.format === PCM && f.bits === 16;
  if (!float && !int16) throw new WavError(`unsupported encoding: format ${f.format}, ${f.bits} bits`);
  if (f.channels < 1 || f.rate < 1) throw new WavError("bad channel count or rate");
  const bytes = f.bits / 8;
  const frames = Math.floor(size / (bytes * f.channels));
  const samples = new Float32Array(frames);
  for (let i = 0; i < frames; i++) {
    let acc = 0;
    for (let c = 0; c < f.channels; c++) {
      const at = start + (i * f.channels + c) * bytes;
      acc += float ? v.getFloat32(at, true) : v.getInt16(at, true) / 32768;
    }
    samples[i] = acc / f.channels;
  }
  return { samples, rate: f.rate };
}
