import { describe, expect, test } from "bun:test";
import fixture from "../../fixtures/spoken-413.explain.json";
import { cardById } from "../src/demo/cards";
import { EngineClient, type WorkerLike } from "../src/engine/client";
import type { FromWorker, ToWorker } from "../src/engine/protocol";
import { buildRequest } from "../src/engine/request";

/** A stand-in Worker: records what the page posts and lets the test reply. */
class FakeWorker implements WorkerLike {
  sent: { msg: ToWorker; transfer: Transferable[] }[] = [];
  terminated = false;
  onmessage: ((ev: MessageEvent<FromWorker>) => void) | null = null;
  onerror: ((ev: ErrorEvent) => void) | null = null;
  postMessage(msg: ToWorker, transfer: Transferable[] = []) {
    this.sent.push({ msg, transfer });
  }
  terminate() {
    this.terminated = true;
  }
  reply(data: FromWorker) {
    this.onmessage?.({ data } as MessageEvent<FromWorker>);
  }
  crash() {
    this.onerror?.({ message: "boom" } as ErrorEvent);
  }
  lastId() {
    const m = this.sent.at(-1)?.msg;
    if (m?.type !== "analyse") throw new Error("no analyse message");
    return m.id;
  }
}

const request = buildRequest(cardById("yi-bei-shui")!);
const pcm = () => new Float32Array(16000);

function setup() {
  const workers: FakeWorker[] = [];
  const client = new EngineClient(() => {
    const w = new FakeWorker();
    workers.push(w);
    return w;
  });
  return { client, workers };
}

describe("EngineClient", () => {
  test("creates the worker lazily, once", () => {
    const { client, workers } = setup();
    expect(workers).toHaveLength(0);
    client.warm();
    client.warm();
    expect(workers).toHaveLength(1);
    expect(workers[0]?.sent.map((s) => s.msg.type)).toEqual(["warm", "warm"]);
  });

  test("posts 16 kHz PCM and the request, transferring the samples", async () => {
    const { client, workers } = setup();
    const samples = pcm();
    const done = client.analyse(samples, request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    const sent = w.sent[0];
    expect(sent?.msg).toMatchObject({
      type: "analyse",
      sampleRate: 16000,
      request: JSON.stringify(request),
      lang: "cmn",
    });
    expect(sent?.transfer).toEqual([samples.buffer]);
    w.reply({ type: "result", id: w.lastId(), json: JSON.stringify(fixture) });
    expect((await done).syllables).toHaveLength(3);
  });

  test("passes progress on", async () => {
    const { client, workers } = setup();
    const stages: string[] = [];
    const done = client.analyse(pcm(), request, (s) => stages.push(s), "voice", "cmn");
    const w = workers[0] as FakeWorker;
    w.reply({ type: "progress", id: w.lastId(), stage: "loading" });
    w.reply({ type: "progress", id: w.lastId(), stage: "measuring" });
    w.reply({ type: "result", id: w.lastId(), json: JSON.stringify(fixture) });
    await done;
    expect(stages).toEqual(["loading", "measuring"]);
  });

  test("rejects an engine error with its message", async () => {
    const { client, workers } = setup();
    const done = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    w.reply({ type: "error", id: w.lastId(), message: "audio is empty" });
    await expect(done).rejects.toThrow("audio is empty");
  });

  test("rejects a reply that is not a valid explanation", async () => {
    const { client, workers } = setup();
    const done = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    w.reply({ type: "result", id: w.lastId(), json: JSON.stringify({ schema: "other" }) });
    await expect(done).rejects.toThrow("schema");
  });

  test("ignores replies for an earlier request", async () => {
    const { client, workers } = setup();
    const first = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    const firstId = w.lastId();
    const second = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    await expect(first).rejects.toThrow("superseded");
    w.reply({ type: "error", id: firstId, message: "stale" });
    w.reply({ type: "result", id: w.lastId(), json: JSON.stringify(fixture) });
    expect((await second).syllables).toHaveLength(3);
  });

  test("a crashed worker rejects the analysis and is replaced next time", async () => {
    const { client, workers } = setup();
    const done = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    workers[0]?.crash();
    await expect(done).rejects.toThrow("worker");
    expect(workers[0]?.terminated).toBe(true);
    const again = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    expect(workers).toHaveLength(2);
    const w = workers[1] as FakeWorker;
    w.reply({ type: "result", id: w.lastId(), json: JSON.stringify(fixture) });
    expect((await again).syllables).toHaveLength(3);
  });

  test("a voice take rolls the register, the sample doesn't", () => {
    const { client, workers } = setup();
    void client.analyse(pcm(), request, () => {}, "voice", "cmn").catch(() => {});
    void client.analyse(pcm(), request, () => {}, "sample", "cmn").catch(() => {});
    const sent = (workers[0] as FakeWorker).sent.map((s) => s.msg);
    expect(sent.map((m) => (m.type === "analyse" ? m.rolling : null))).toEqual([true, false]);
  });

  test("a fatal engine error (a WebAssembly trap) rejects and replaces the worker", async () => {
    const { client, workers } = setup();
    const done = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    w.reply({ type: "error", id: w.lastId(), message: "unreachable", fatal: true });
    await expect(done).rejects.toThrow("unreachable");
    expect(w.terminated).toBe(true);
    const again = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    expect(workers).toHaveLength(2);
    const w2 = workers[1] as FakeWorker;
    w2.reply({ type: "result", id: w2.lastId(), json: JSON.stringify(fixture) });
    expect((await again).syllables).toHaveLength(3);
  });

  test("an ordinary engine error keeps the worker (and its register)", async () => {
    const { client, workers } = setup();
    const done = client.analyse(pcm(), request, () => {}, "voice", "cmn");
    const w = workers[0] as FakeWorker;
    w.reply({ type: "error", id: w.lastId(), message: "audio is empty" });
    await expect(done).rejects.toThrow("audio is empty");
    expect(w.terminated).toBe(false);
    void client.analyse(pcm(), request, () => {}, "voice", "cmn").catch(() => {});
    expect(workers).toHaveLength(1);
  });

  test("refuses audio that isn't 16 kHz-sized for the engine (empty or over 30 s)", async () => {
    const { client } = setup();
    await expect(client.analyse(new Float32Array(0), request, () => {}, "voice", "cmn")).rejects.toThrow();
    await expect(client.analyse(new Float32Array(16000 * 30 + 1), request, () => {}, "voice", "cmn")).rejects.toThrow();
  });
});
