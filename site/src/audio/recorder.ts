// The demo's microphone: the recording kit's capture (voice processing off, proven on iOS
// Safari), its resampler and its silence check, imported from kit/app rather than copied.
import { isInAppBrowser } from "../../../kit/app/browser.js";
import { Capture, captureSupported, MicError, POST_ROLL_S, PRE_ROLL_S } from "../../../kit/app/capture.js";
import { resample, TARGET_RATE } from "../../../kit/app/resample.js";
import { isSilentTake } from "../../../kit/app/silence.js";
import { MAX_CAP_MS } from "../demo/state";

/** The longest take the engine is given: the longest cap plus the kit's pre- and post-roll. */
export const MAX_TAKE_S = MAX_CAP_MS / 1000 + PRE_ROLL_S + POST_ROLL_S;

export type MicFailure = "blocked" | "no-mic" | "unsupported";

export function micErrorKind(e: unknown): MicFailure {
  if (e instanceof MicError) {
    if (e.kind === "blocked") return "blocked";
    if (e.kind === "unsupported") return "unsupported";
  }
  return "no-mic";
}

/** Why recording can't work in this browser at all, or null if it can. */
export function environmentError(userAgent: string, canCapture: boolean): "in-app" | "unsupported" | null {
  if (isInAppBrowser(userAgent)) return "in-app";
  return canCapture ? null : "unsupported";
}

/** Judges silence at the device rate, cuts to MAX_TAKE_S, resamples to 16 kHz. */
export function prepareTake(samples: Float32Array, rate: number): { pcm: Float32Array; silent: boolean } {
  if (samples.length === 0) return { pcm: new Float32Array(0), silent: true };
  const silent = isSilentTake(samples, rate);
  const kept = samples.subarray(0, Math.round(MAX_TAKE_S * rate));
  return { pcm: resample(kept, rate, TARGET_RATE), silent };
}

export class Recorder {
  private readonly capture = new Capture();

  static environmentError(): "in-app" | "unsupported" | null {
    return environmentError(navigator.userAgent, captureSupported());
  }

  /** Call synchronously from the tap handler (iOS needs the gesture). Rejects with a MicFailure. */
  async open(onInterrupt: () => void): Promise<void> {
    this.capture.onInterrupt = onInterrupt;
    try {
      await this.capture.open();
    } catch (e) {
      this.capture.close();
      throw micErrorKind(e);
    }
  }

  onLevel(listener: (db: number) => void): () => void {
    return this.capture.onLevel(listener);
  }

  start(): void {
    this.capture.start();
  }

  /** Ends the take and releases the microphone, so the browser's recording indicator goes off. */
  async stop(): Promise<{ pcm: Float32Array; silent: boolean }> {
    const rate = this.capture.rate;
    const samples = await this.capture.stop();
    this.capture.close();
    return prepareTake(samples, rate);
  }

  close(): void {
    this.capture.close();
  }
}
