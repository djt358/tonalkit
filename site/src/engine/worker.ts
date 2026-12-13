// The engine worker. It alone loads the WASM engine (/engine/tonalkit_wasm.js, wasm-bindgen
// --target web output), so analysis never blocks the page.
import { fakeEngine } from "./fake";
import type { ToWorker } from "./protocol";
import type { EngineModule } from "./types";
import { WorkerCore } from "./worker-core";

/** Where build.ts puts scripts/build-wasm.sh's output. A variable, so the bundler leaves it be. */
const ENGINE_URL = "/engine/tonalkit_wasm.js";

let fake: Parameters<typeof fakeEngine>[0] = "auto";

const load = __FAKE_ENGINE__
  ? async (): Promise<EngineModule> => fakeEngine(fake)
  : async (): Promise<EngineModule> => (await import(/* webpackIgnore: true */ ENGINE_URL)) as EngineModule;

const scope = self as unknown as DedicatedWorkerGlobalScope;
const core = new WorkerCore({
  load,
  pack: { toml: __PACK_TOML__, calib: __PACK_CALIB__ },
  post: (msg) => scope.postMessage(msg),
});

scope.onmessage = (ev: MessageEvent<ToWorker>) => {
  if (__FAKE_ENGINE__ && ev.data.type === "analyse" && ev.data.fake) {
    // The fake engine is rebuilt per request so the scenario can change.
    fake = ev.data.fake;
    core.reset();
  }
  void core.handle(ev.data);
};
