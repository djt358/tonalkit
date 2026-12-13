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
    analyze: (pcm, rate, register) => {
      calls.push(`analyze ${pcm.length} ${rate}${register === undefined ? "" : ` ${register}`}`);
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
    packs: { cmn: { toml: "TOML", calib: "CALIB" }, yor: { toml: "YOR", calib: null } },
    post: (m) => posted.push(m),
  });
  return { core, posted, loads };
}

const analyse = (id = 1, rolling = false, lang = "cmn") => ({
  type: "analyse" as const,
  id,
  pcm: new Float32Array(160),
  sampleRate: 16000 as const,
  request: "REQ",
  lang,
  rolling,
});

const REGISTER = JSON.stringify(fixture.register_update);

/** An engine whose explain returns each of `replies` in turn (the last one repeats). */
function scripted(replies: unknown[]) {
  let n = 0;
  return engine({
    explain: () => JSON.stringify(replies[Math.min(n++, replies.length - 1)]),
  });
}

const notMeasured = () => {
  const e = structuredClone(fixture) as typeof fixture;
  for (const s of e.syllables) Object.assign(s, { status: "not_measured", measured: null, heard: null, deltas: [] });
  e.register_update = { ...e.register_update, n_syllables: 0 };
  return e;
};

const analyzeCalls = (calls: string[]) => calls.filter((c) => c.startsWith("analyze"));

describe("WorkerCore", () => {
  test("grades with the card's language's pack; a pack with no calibration passes none", async () => {
    const { mod, calls } = engine();
    const { core, posted } = setup(mod);
    await core.handle(analyse(1, false, "yor"));
    expect(calls.at(-1)).toBe('explain {"analysis":1} YOR undefined REQ');
    expect(posted.at(-1)).toMatchObject({ type: "result", id: 1 });
  });

  test("a language with no pack is an error, and nothing is analysed", async () => {
    for (const lang of ["xx", "", "toString", "__proto__"]) {
      const { mod, calls } = engine();
      const { core, posted } = setup(mod);
      await core.handle(analyse(7, false, lang));
      expect(posted.at(-1)).toEqual({ type: "error", id: 7, message: `no pack for language ${JSON.stringify(lang)}` });
      expect(analyzeCalls(calls)).toEqual([]);
    }
  });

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
      packs: { cmn: { toml: "T", calib: "C" } },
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

describe("WorkerCore rolling register (in memory, this page only)", () => {
  test("a voice take is analysed with the previous voice take's register_update", async () => {
    const { mod, calls } = engine();
    const { core } = setup(mod);
    await core.handle(analyse(1, true));
    await core.handle(analyse(2, true));
    expect(analyzeCalls(calls)).toEqual(["analyze 160 16000", `analyze 160 16000 ${REGISTER}`]);
  });

  test("the sample neither uses nor changes the visitor's register (another speaker)", async () => {
    const { mod, calls } = engine();
    const { core } = setup(mod);
    await core.handle(analyse(1, false));
    await core.handle(analyse(2, true));
    await core.handle(analyse(3, false));
    await core.handle(analyse(4, true));
    expect(analyzeCalls(calls)).toEqual([
      "analyze 160 16000",
      "analyze 160 16000",
      "analyze 160 16000",
      `analyze 160 16000 ${REGISTER}`,
    ]);
  });

  test("a take with every syllable not measured (a cough) resets it", async () => {
    const { mod, calls } = scripted([fixture, notMeasured(), fixture]);
    const { core } = setup(mod);
    for (const id of [1, 2, 3, 4]) await core.handle(analyse(id, true));
    expect(analyzeCalls(calls)).toEqual([
      "analyze 160 16000",
      `analyze 160 16000 ${REGISTER}`,
      "analyze 160 16000",
      `analyze 160 16000 ${REGISTER}`,
    ]);
  });

  test("a register_update with no syllables behind it is not kept", async () => {
    const e = structuredClone(fixture);
    e.register_update = { ...e.register_update, n_syllables: 0 };
    const { mod, calls } = scripted([fixture, e]);
    const { core } = setup(mod);
    for (const id of [1, 2, 3]) await core.handle(analyse(id, true));
    expect(analyzeCalls(calls)).toEqual(["analyze 160 16000", `analyze 160 16000 ${REGISTER}`, "analyze 160 16000"]);
  });

  const broken: [string, unknown][] = [
    ["missing", undefined],
    ["null", null],
    ["a string level", { ...fixture.register_update, floor_st: "9" }],
    ["a missing level", { median_st: 17, ceil_st: 24, n_syllables: 3 }],
    ["a fractional count", { ...fixture.register_update, n_syllables: 1.5 }],
  ];
  for (const [name, value] of broken) {
    test(`a register_update that is ${name} is dropped, not passed on`, async () => {
      const e = structuredClone(fixture) as Record<string, unknown>;
      if (value === undefined) delete e.register_update;
      else e.register_update = value;
      const { mod, calls } = scripted([fixture, e]);
      const { core } = setup(mod);
      for (const id of [1, 2, 3]) await core.handle(analyse(id, true));
      expect(analyzeCalls(calls).at(-1)).toBe("analyze 160 16000");
    });
  }

  test("a reply that is not JSON resets it", async () => {
    let n = 0;
    const { mod, calls } = engine({ explain: () => (n++ === 1 ? "{" : JSON.stringify(fixture)) });
    const { core } = setup(mod);
    for (const id of [1, 2, 3]) await core.handle(analyse(id, true));
    expect(analyzeCalls(calls).at(-1)).toBe("analyze 160 16000");
  });

  test("an engine error keeps the register it had (nothing was learned)", async () => {
    let n = 0;
    const { mod, calls } = engine();
    const explain = mod.explain;
    mod.explain = (...a) => {
      if (n++ === 1) throw new Error("bad request");
      return explain(...a);
    };
    const { core } = setup(mod);
    for (const id of [1, 2, 3]) await core.handle(analyse(id, true));
    expect(analyzeCalls(calls).at(-1)).toBe(`analyze 160 16000 ${REGISTER}`);
  });
});

describe("WorkerCore after a WebAssembly trap", () => {
  test("a RuntimeError is posted as fatal, so the page replaces the worker", async () => {
    const { mod } = engine({
      analyze: () => {
        throw new WebAssembly.RuntimeError("unreachable");
      },
    });
    const { core, posted } = setup(mod);
    await core.handle(analyse(5, true));
    expect(posted.at(-1)).toEqual({ type: "error", id: 5, message: "unreachable", fatal: true });
  });

  test("an ordinary error is not fatal", async () => {
    const { mod } = engine({
      analyze: () => {
        throw new Error("audio longer than 30 s");
      },
    });
    const { core, posted } = setup(mod);
    await core.handle(analyse(6));
    expect(posted.at(-1)).not.toHaveProperty("fatal");
  });
});
