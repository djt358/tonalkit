// The WebAssembly build gives the CLI's numbers: fixtures/spoken-413.wav through `analyze` and
// `assess` reproduces fixtures/spoken-413.assessment.json, and `explain` reproduces
// fixtures/spoken-413.explain.json, every number within 1e-4 (ruling R41). Failures throw an
// Error carrying the library's own message.
//
// Run against a `--target web` build (what the site loads):
//   scripts/build-wasm.sh "$dir" --target web
//   TONALKIT_WASM_DIR="$dir" node --test crates/tonalkit-wasm/tests/parity.test.mjs

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO = fileURLToPath(new URL("../../../", import.meta.url));
const RATE = 16000;
const TOLERANCE = 1e-4;

const dir = process.env.TONALKIT_WASM_DIR;
assert.ok(dir, "set TONALKIT_WASM_DIR to a scripts/build-wasm.sh output directory");
const wasm = await import(pathToFileURL(join(dir, "tonalkit_wasm.js")).href);
wasm.initSync({ module: readFileSync(join(dir, "tonalkit_wasm_bg.wasm")) });

const packToml = readFileSync(join(REPO, "packs/cmn/cmn.toml"), "utf8");
const calibJson = readFileSync(join(REPO, "packs/cmn/cmn.calib.json"), "utf8");
const fixture = (name) => JSON.parse(readFileSync(join(REPO, "fixtures", name), "utf8"));

/** The samples of a mono 32-bit float WAV. */
function readWav(path) {
  const bytes = readFileSync(path);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const tag = (at) => bytes.toString("latin1", at, at + 4);
  assert.equal(tag(0), "RIFF");
  assert.equal(tag(8), "WAVE");
  let format = null;
  for (let at = 12; at + 8 <= bytes.length; ) {
    const size = view.getUint32(at + 4, true);
    const body = at + 8;
    if (tag(at) === "fmt ") {
      format = {
        channels: view.getUint16(body + 2, true),
        rate: view.getUint32(body + 4, true),
        bits: view.getUint16(body + 14, true),
      };
    } else if (tag(at) === "data") {
      assert.deepEqual(format, { channels: 1, rate: RATE, bits: 32 });
      const pcm = new Float32Array(size / 4);
      for (let i = 0; i < pcm.length; i++) pcm[i] = view.getFloat32(body + 4 * i, true);
      return pcm;
    }
    at = body + size + (size & 1);
  }
  throw new Error(`${path} has no data chunk`);
}

const pcm = readWav(join(REPO, "fixtures/spoken-413.wav"));

/** The request `tonalkit assess --tones "4 1 3" --labels "yi bei shui"` makes. */
const grading = { accent: "cmn-standard", style: null, style_weight: 0.0 };
const target = (tone, label = null) => ({ tone, lexical_variants: [], label });
const request413 = {
  grading,
  intended: {
    id: "intended",
    targets: [target("4", "yi"), target("1", "bei"), target("3", "shui")],
  },
};

/**
 * The largest numeric |want - got| anywhere in two parsed JSON values; throws at the first place
 * they differ otherwise (a number off by more than `tol`, or any string, bool, null, array
 * length, object key or type that is not identical).
 */
function jsonMaxDiff(want, got, tol = TOLERANCE, path = "$") {
  if (typeof want === "number" && typeof got === "number") {
    const diff = Math.abs(want - got);
    if (!(diff <= tol)) throw new Error(`${path}: ${want} vs ${got} (|diff| ${diff})`);
    return diff;
  }
  if (Array.isArray(want) && Array.isArray(got)) {
    if (want.length !== got.length) {
      throw new Error(`${path}: ${want.length} elements vs ${got.length}`);
    }
    return want.reduce((m, w, i) => Math.max(m, jsonMaxDiff(w, got[i], tol, `${path}[${i}]`)), 0);
  }
  const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  if (isObject(want) && isObject(got)) {
    const keys = Object.keys(want).sort();
    assert.deepEqual(Object.keys(got).sort(), keys, `${path}: keys differ`);
    return keys.reduce((m, k) => Math.max(m, jsonMaxDiff(want[k], got[k], tol, `${path}.${k}`)), 0);
  }
  if (want !== got) throw new Error(`${path}: ${JSON.stringify(want)} vs ${JSON.stringify(got)}`);
  return 0;
}

const started = performance.now();
const analysisJson = wasm.analyze(pcm, RATE);
const analyzeMs = performance.now() - started;

test("the comparer catches a drift", () => {
  const want = { a: [1.0, { b: "x", c: null }], d: true };
  assert.equal(jsonMaxDiff(want, structuredClone(want)), 0);
  assert.ok(jsonMaxDiff(want, { a: [1.00005, { b: "x", c: null }], d: true }) > 0);
  for (const bad of [
    { a: [1.001, { b: "x", c: null }], d: true },
    { a: [1.0, { b: "y", c: null }], d: true },
    { a: [1.0, { b: "x", c: 0 }], d: true },
    { a: [1.0], d: true },
    { a: [1.0, { b: "x", c: null }], d: 1 },
    { a: [1.0, { b: "x", c: null }], d: true, e: 0 },
  ]) {
    assert.throws(() => jsonMaxDiff(want, bad));
  }
});

test("analyze then assess reproduces the CLI's assessment", () => {
  console.log(`analyze: ${pcm.length / RATE} s of audio in ${analyzeMs.toFixed(0)} ms`);
  const got = JSON.parse(
    wasm.assess(analysisJson, packToml, calibJson, JSON.stringify(request413)),
  );
  const max = jsonMaxDiff(fixture("spoken-413.assessment.json"), got);
  console.log(`assessment parity: json max |diff| = ${max}`);
  assert.equal(got.intended_rank, 1);
});

test("explain reproduces the Rust explanation", () => {
  const got = JSON.parse(
    wasm.explain(analysisJson, packToml, calibJson, JSON.stringify(request413)),
  );
  const max = jsonMaxDiff(fixture("spoken-413.explain.json"), got);
  console.log(`explanation parity: json max |diff| = ${max}`);
  assert.equal(got.schema, "tonalkit.explain.v1");
  assert.deepEqual(
    got.syllables.map((s) => s.label),
    ["yi", "bei", "shui"],
  );
});

test("explain's register_update is assess's, and the next analyze takes it back", () => {
  const request = JSON.stringify(request413);
  const explained = JSON.parse(wasm.explain(analysisJson, packToml, calibJson, request));
  const assessed = JSON.parse(wasm.assess(analysisJson, packToml, calibJson, request));
  assert.deepEqual(explained.register_update, assessed.register_update);
  assert.equal(explained.register_update.n_syllables, 3);
  const next = JSON.parse(wasm.analyze(pcm, RATE, JSON.stringify(explained.register_update)));
  assert.equal(next.register_source, "Given");
  assert.deepEqual(next.register, explained.register_update);
});

test("decode and lattice answer in the library's schema", () => {
  const candidates = [request413.intended, { id: "d1", targets: [target("1"), target("1"), target("3")] }];
  const decoded = JSON.parse(
    wasm.decode(analysisJson, packToml, calibJson, JSON.stringify(grading), JSON.stringify(candidates)),
  );
  assert.equal(decoded.candidates[0].id, "intended");
  assert.equal(decoded.candidates.length, 2);
  const lattice = JSON.parse(wasm.lattice(analysisJson, packToml, calibJson, JSON.stringify(grading)));
  assert.equal(lattice.schema, "tonalkit.lattice.v1");
  assert.equal(lattice.tbus.length, 3);
});

test("the calibration is optional", () => {
  const got = JSON.parse(wasm.explain(analysisJson, packToml, undefined, JSON.stringify(request413)));
  assert.equal(got.syllables.length, 3);
});

test("a stored register is used", () => {
  const register = { floor_st: 9.0, median_st: 17.5, ceil_st: 24.3, n_syllables: 30 };
  const analysis = JSON.parse(wasm.analyze(pcm, RATE, JSON.stringify(register)));
  assert.deepEqual(analysis.register, register);
  assert.equal(analysis.register_source, "Given");
});

/** Asserts `fn` throws a real Error whose message is exactly `message`, or matches it. */
function throwsWith(fn, message) {
  assert.throws(fn, (e) => {
    assert.ok(e instanceof Error, `threw ${e}, not an Error`);
    if (message instanceof RegExp) assert.match(e.message, message);
    else assert.equal(e.message, message);
    return true;
  });
}

test("empty audio throws the library's message", () => {
  throwsWith(() => wasm.analyze(new Float32Array(0), RATE), "audio is empty");
});

test("44.1 kHz throws the library's message", () => {
  throwsWith(
    () => wasm.analyze(new Float32Array(44100), 44100),
    "unsupported sample rate 44100 Hz (expected 16000 Hz)",
  );
  for (const rate of [-1, 16000.5, Number.NaN, 2 ** 32]) {
    throwsWith(() => wasm.analyze(pcm, rate), /^unsupported sample rate .* Hz \(expected 16000 Hz\)$/);
  }
});

test("31 s of audio throws the library's message", () => {
  throwsWith(
    () => wasm.analyze(new Float32Array(31 * RATE), RATE),
    "audio is 31 s long; at most 30 s can be assessed",
  );
});

test("a malformed pack throws the library's message", () => {
  for (const call of [
    () => wasm.assess(analysisJson, "[pack", calibJson, JSON.stringify(request413)),
    () => wasm.explain(analysisJson, "[pack", calibJson, JSON.stringify(request413)),
  ]) {
    throwsWith(call, /^pack parse error: /);
  }
});

test("a tone outside the pack throws the library's message", () => {
  const bad = structuredClone(request413);
  bad.intended.targets[1].tone = "9";
  throwsWith(
    () => wasm.explain(analysisJson, packToml, calibJson, JSON.stringify(bad)),
    'unknown tone ToneId("9")',
  );
});

test("JSON that does not parse names the argument", () => {
  throwsWith(() => wasm.explain("{", packToml, calibJson, "{}"), /^invalid analysis_json: /);
  throwsWith(() => wasm.explain(analysisJson, packToml, calibJson, "{}"), /^invalid request_json: /);
  throwsWith(() => wasm.analyze(pcm, RATE, "[]"), /^invalid register_json: /);
});

test("silence explains to unmeasured syllables, not an error", () => {
  const silent = wasm.analyze(new Float32Array(RATE), RATE);
  const got = JSON.parse(wasm.explain(silent, packToml, calibJson, JSON.stringify(request413)));
  assert.deepEqual(
    got.syllables.map((s) => [s.status, s.measured]),
    [
      ["not_measured", null],
      ["not_measured", null],
      ["not_measured", null],
    ],
  );
  assert.equal(got.overall, null);
});
