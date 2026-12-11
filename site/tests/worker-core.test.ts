import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import type { FromWorker } from "../src/engine/protocol";
import type { EngineModule } from "../src/engine/types";
import { WorkerCore } from "../src/engine/worker-core";

function engine(over: Partial<EngineModule> = {}) {
  const calls: string[] = [];
  const mod: EngineModule = {
    default: async () => {
      calls.push("init");
    },
    analyze: (pcm, rate) => {
      calls.push(`analyze ${pcm.length} ${rate}`);
      return '{"analysis":1}';
    },
    explain: (analysis, toml, calib, req) => {
      calls.push(`explain ${analysis} ${toml} ${calib} ${req}`);
      return JSON.stringify(fixture);
    },
    ...over,
  };
  return { mod, calls };
}

function setup(mod: EngineModule, loads = { n: 0 }) {
  const posted: FromWorker[] = [];
  const core = new WorkerCore({
    load: async () => {
      loads.n++;
      return mod;
    },
    pack: { toml: "TOML", calib: "CALIB" },
    post: (m) => posted.push(m),
  });
  return { core, posted, loads };
}

const analyse = (id = 1) => ({
  type: "analyse" as const,
  id,
  pcm: new Float32Array(160),
  sampleRate: 16000 as const,
  request: "REQ",
});

describe("WorkerCore", () => {
  test("loads the engine once, then analyses and explains with the pack and request", async () => {
    const { mod, calls } = engine();
    const { core, posted, loads } = setup(mod);
    await core.handle(analyse(1));
    await core.handle(analyse(2));
    expect(loads.n).toBe(1);
    expect(calls).toEqual([
      "init",
      "analyze 160 16000",
      'explain {"analysis":1} TOML CALIB REQ',
      "analyze 160 16000",
      'explain {"analysis":1} TOML CALIB REQ',
    ]);
    expect(posted.filter((p) => p.type === "result").map((p) => p.id)).toEqual([1, 2]);
  });

  test("reports loading, then measuring, then the result", async () => {
    const { mod } = engine();
    const { core, posted } = setup(mod);
    await core.handle(analyse(7));
    expect(posted.map((p) => (p.type === "progress" ? p.stage : p.type))).toEqual(["loading", "measuring", "result"]);
  });

  test("warm loads the engine without analysing", async () => {
    const { mod, calls } = engine();
    const { core, posted } = setup(mod);
    await core.handle({ type: "warm" });
    expect(calls).toEqual(["init"]);
    expect(posted).toEqual([]);
  });

  test("an engine exception is posted as an error with its message", async () => {
    const { mod } = engine({
      analyze: () => {
        throw new Error("audio longer than 30 s");
      },
    });
    const { core, posted } = setup(mod);
    await core.handle(analyse(3));
    expect(posted.at(-1)).toEqual({ type: "error", id: 3, message: "audio longer than 30 s" });
  });

  test("a failed load is an error, and the next request tries loading again", async () => {
    const { mod } = engine();
    let fail = true;
    const posted: FromWorker[] = [];
    let loads = 0;
    const core = new WorkerCore({
      load: async () => {
        loads++;
        if (fail) throw new Error("fetch failed");
        return mod;
      },
      pack: { toml: "T", calib: "C" },
      post: (m) => posted.push(m),
    });
    await core.handle(analyse(1));
    expect(posted.at(-1)).toMatchObject({ type: "error", id: 1 });
    fail = false;
    await core.handle(analyse(2));
    expect(posted.at(-1)).toMatchObject({ type: "result", id: 2 });
    expect(loads).toBe(2);
  });

  test("a thrown non-Error still gives a message", async () => {
    const { mod } = engine({
      explain: () => {
        throw "bad pack";
      },
    });
    const { core, posted } = setup(mod);
    await core.handle(analyse(4));
    expect(posted.at(-1)).toEqual({ type: "error", id: 4, message: "bad pack" });
  });

  test("reset makes the next request load the engine again", async () => {
    const { mod } = engine();
    const { core, loads } = setup(mod);
    await core.handle(analyse(1));
    core.reset();
    await core.handle(analyse(2));
    expect(loads.n).toBe(2);
  });
});
