import { describe, expect, test } from "bun:test";
import { MicError } from "../../kit/app/capture.js";
import { environmentError, MAX_TAKE_S, micErrorKind, prepareTake } from "../src/audio/recorder";

const tone = (rate: number, seconds: number, amp = 0.3) =>
  Float32Array.from({ length: Math.round(rate * seconds) }, (_, i) => amp * Math.sin((2 * Math.PI * 220 * i) / rate));

describe("micErrorKind", () => {
  test("maps the kit's MicError kinds and the browser's error names", () => {
    expect(micErrorKind(new MicError("blocked", { name: "NotAllowedError" }))).toBe("blocked");
    expect(micErrorKind(new MicError("unsupported", { name: "TypeError" }))).toBe("unsupported");
    expect(micErrorKind(new MicError("generic", { name: "NotFoundError" }))).toBe("no-mic");
    expect(micErrorKind(new MicError("generic", { name: "NotReadableError" }))).toBe("no-mic");
    expect(micErrorKind(new Error("anything else"))).toBe("no-mic");
  });
});

describe("environmentError", () => {
  test("an in-app browser comes first, since it may also lack recording", () => {
    const wechat = "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile/15E148 MicroMessenger/8.0.49";
    expect(environmentError(wechat, true)).toBe("in-app");
    expect(environmentError(wechat, false)).toBe("in-app");
  });

  test("no capture support is unsupported", () => {
    expect(environmentError("Mozilla/5.0 Firefox/130.0", false)).toBe("unsupported");
  });

  test("an ordinary browser that can record is fine", () => {
    expect(environmentError("Mozilla/5.0 Firefox/130.0", true)).toBeNull();
  });
});

describe("prepareTake", () => {
  test("resamples any device rate to 16 kHz", () => {
    for (const rate of [48000, 44100, 22050, 16000, 96000, 8000]) {
      const { pcm, silent } = prepareTake(tone(rate, 1), rate);
      expect(silent).toBe(false);
      expect(Math.abs(pcm.length - 16000)).toBeLessThanOrEqual(1);
    }
  });

  test("a take of zeros or room noise is silent", () => {
    expect(prepareTake(new Float32Array(48000), 48000).silent).toBe(true);
    expect(prepareTake(tone(48000, 1, 0.0005), 48000).silent).toBe(true);
  });

  test("a take longer than the cap plus its pre- and post-roll is cut to that length", () => {
    expect(MAX_TAKE_S).toBeCloseTo(4.6, 9);
    const { pcm } = prepareTake(tone(48000, 10), 48000);
    expect(pcm.length).toBe(Math.round(16000 * MAX_TAKE_S));
  });

  test("an empty take is silent and empty", () => {
    expect(prepareTake(new Float32Array(0), 48000)).toEqual({ pcm: new Float32Array(0), silent: true });
  });
});
