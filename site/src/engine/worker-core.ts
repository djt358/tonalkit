// The engine worker's logic, apart from the Worker global so it can be tested: load the engine
// once (wasm-bindgen init), then analyse the PCM and explain it against the card's request.
//
// The visitor's pitch register rolls from take to take: each take of their own voice is analysed
// with the register_update the previous one left. It lives only in this worker's memory: never
// stored, never sent anywhere, gone on reload. A take with nothing measured (a cough, silence)
// resets it, so noise can't skew the next take.
import type { FromWorker, ToWorker } from "./protocol";
import type { EngineModule } from "./types";

/** A language pack as text: its TOML, and its calibration JSON or null for the engine's seed. */
export interface PackText {
  toml: string;
  calib: string | null;
}

export interface WorkerDeps {
  load: () => Promise<EngineModule>;
  /** Every language's pack, by language id. */
  packs: Readonly<Record<string, PackText>>;
  post: (msg: FromWorker) => void;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** The register to analyse the next take with, as JSON, or null to start cold. */
export function nextRegister(explanationJson: string): string | null {
  let e: { syllables?: unknown; register_update?: unknown };
  try {
    e = JSON.parse(explanationJson);
  } catch {
    return null;
  }
  const syllables = Array.isArray(e?.syllables) ? (e.syllables as { status?: unknown }[]) : [];
  if (!syllables.some((s) => s?.status === "measured" || s?.status === "partial")) return null;
  const r = e.register_update as Record<string, unknown> | null | undefined;
  if (typeof r !== "object" || r === null) return null;
  const { floor_st, median_st, ceil_st, n_syllables } = r;
  if (![floor_st, median_st, ceil_st].every(finite)) return null;
  if (!finite(n_syllables) || !Number.isInteger(n_syllables) || n_syllables <= 0) return null;
  return JSON.stringify({ floor_st, median_st, ceil_st, n_syllables });
}

export class WorkerCore {
  private engine: Promise<EngineModule> | null = null;
  /** The visitor's register after their last take, as JSON; null before the first. */
  private register: string | null = null;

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
    this.register = null;
  }

  async handle(msg: ToWorker): Promise<void> {
    if (msg.type === "warm") {
      await this.ready().catch(() => {});
      return;
    }
    const { id } = msg;
    try {
      const pack = Object.hasOwn(this.deps.packs, msg.lang) ? this.deps.packs[msg.lang] : undefined;
      if (!pack) throw new Error(`no pack for language ${JSON.stringify(msg.lang)}`);
      this.deps.post({ type: "progress", id, stage: "loading" });
      const engine = await this.ready();
      this.deps.post({ type: "progress", id, stage: "measuring" });
      const register = msg.rolling && this.register !== null ? [this.register] : [];
      const analysis = engine.analyze(msg.pcm, msg.sampleRate, ...register);
      const json = engine.explain(analysis, pack.toml, pack.calib ?? undefined, msg.request);
      if (msg.rolling) this.register = nextRegister(json);
      this.deps.post({ type: "result", id, json });
    } catch (e) {
      if (e instanceof WebAssembly.RuntimeError) {
        // A trap can leave the instance's memory inconsistent: the page replaces this worker.
        this.reset();
        this.deps.post({ type: "error", id, message: message(e), fatal: true });
        return;
      }
      this.deps.post({ type: "error", id, message: message(e) });
    }
  }
}
