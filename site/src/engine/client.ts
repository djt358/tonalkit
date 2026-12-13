// The page's side of the engine: posts 16 kHz PCM and the card's request to the worker and
// resolves with a validated Explanation. Only this file talks to the worker.
import type { FakeScenario, FromWorker, ToWorker } from "./protocol";
import type { Request } from "./request";
import type { Explanation } from "./types";
import { parseExplanation } from "./validate";

export const ENGINE_RATE = 16000;
export const ENGINE_MAX_S = 30;

export interface WorkerLike {
  postMessage(msg: ToWorker, transfer?: Transferable[]): void;
  onmessage: ((ev: MessageEvent<FromWorker>) => void) | null;
  onerror: ((ev: ErrorEvent) => void) | null;
  terminate(): void;
}

export type Progress = (stage: "loading" | "measuring") => void;

/** Whose audio it is: the visitor's own voice (rolls their register) or the sample. */
export type Source = "voice" | "sample";

interface Pending {
  id: number;
  resolve: (e: Explanation) => void;
  reject: (e: Error) => void;
  progress: Progress;
}

export class EngineClient {
  private worker: WorkerLike | null = null;
  private pending: Pending | null = null;
  private nextId = 1;
  fake: FakeScenario | undefined;

  constructor(private readonly create: () => WorkerLike) {}

  private get live(): WorkerLike {
    if (!this.worker) {
      const w = this.create();
      w.onmessage = (ev) => this.receive(ev.data);
      w.onerror = (ev) => this.crashed(ev);
      this.worker = w;
    }
    return this.worker;
  }

  /** Starts loading the engine in the background, so the first analysis is quicker. */
  warm(): void {
    this.live.postMessage({ type: "warm" });
  }

  analyse(pcm: Float32Array, request: Request, progress: Progress, source: Source, lang: string): Promise<Explanation> {
    if (pcm.length === 0 || pcm.length > ENGINE_RATE * ENGINE_MAX_S) {
      return Promise.reject(new RangeError(`audio must be 1 sample to ${ENGINE_MAX_S} s at 16 kHz`));
    }
    this.pending?.reject(new Error("superseded by a newer analysis"));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending = { id, resolve, reject, progress };
      const msg: ToWorker = {
        type: "analyse",
        id,
        pcm,
        sampleRate: ENGINE_RATE,
        request: JSON.stringify(request),
        lang,
        rolling: source === "voice",
      };
      if (this.fake) msg.fake = this.fake;
      this.live.postMessage(msg, [pcm.buffer]);
    });
  }

  private receive(msg: FromWorker): void {
    const p = this.pending;
    if (!p || msg.id !== p.id) return;
    if (msg.type === "progress") {
      p.progress(msg.stage);
      return;
    }
    this.pending = null;
    if (msg.type === "error") {
      // After a WebAssembly trap the instance may be corrupt: start a fresh worker next time.
      if (msg.fatal) this.discard();
      p.reject(new Error(msg.message));
      return;
    }
    try {
      p.resolve(parseExplanation(msg.json));
    } catch (e) {
      p.reject(e as Error);
    }
  }

  private discard(): void {
    this.worker?.terminate();
    this.worker = null;
  }

  private crashed(ev: ErrorEvent): void {
    this.discard();
    const p = this.pending;
    this.pending = null;
    p?.reject(new Error(`engine worker failed: ${ev.message}`));
  }
}
