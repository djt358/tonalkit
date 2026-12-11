// The engine worker's logic, apart from the Worker global so it can be tested: load the engine
// once (wasm-bindgen init), then analyse the PCM and explain it against the card's request.
import type { FromWorker, ToWorker } from "./protocol";
import type { EngineModule } from "./types";

export interface WorkerDeps {
  load: () => Promise<EngineModule>;
  pack: { toml: string; calib: string };
  post: (msg: FromWorker) => void;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export class WorkerCore {
  private engine: Promise<EngineModule> | null = null;

  constructor(private readonly deps: WorkerDeps) {}

  private ready(): Promise<EngineModule> {
    if (!this.engine) {
      this.engine = this.deps.load().then(async (mod) => {
        await mod.default();
        return mod;
      });
      // A failed load is retried by the next request.
      this.engine.catch(() => {
        this.engine = null;
      });
    }
    return this.engine;
  }

  /** Forgets the loaded engine (dev fake engine only: a new scenario). */
  reset(): void {
    this.engine = null;
  }

  async handle(msg: ToWorker): Promise<void> {
    if (msg.type === "warm") {
      await this.ready().catch(() => {});
      return;
    }
    const { id } = msg;
    try {
      this.deps.post({ type: "progress", id, stage: "loading" });
      const engine = await this.ready();
      this.deps.post({ type: "progress", id, stage: "measuring" });
      const analysis = engine.analyze(msg.pcm, msg.sampleRate);
      const json = engine.explain(analysis, this.deps.pack.toml, this.deps.pack.calib, msg.request);
      this.deps.post({ type: "result", id, json });
    } catch (e) {
      this.deps.post({ type: "error", id, message: message(e) });
    }
  }
}
