// The worker boundary: an Explanation is checked field by field before anything draws it. Wrong
// schema, missing fields, non-finite numbers (R12) or unknown kinds are an ExplanationError, so
// the page says something went wrong instead of drawing nonsense.
import {
  DELTA_KINDS,
  type Delta,
  type DeltaKind,
  EXPLAIN_SCHEMA,
  type ExplainedSyllable,
  type Explanation,
  type PitchFrame,
  type Register,
  SYLLABLE_STATUSES,
  type SyllableStatus,
} from "./types";

export class ExplanationError extends Error {
  override name = "ExplanationError";
}

type Obj = Record<string, unknown>;

function fail(path: string, why: string): never {
  throw new ExplanationError(`explanation: ${path} ${why}`);
}

function obj(v: unknown, path: string): Obj {
  if (typeof v !== "object" || v === null || Array.isArray(v)) fail(path, "is not an object");
  return v as Obj;
}

function list(v: unknown, path: string): unknown[] {
  if (!Array.isArray(v)) fail(path, "is not a list");
  return v;
}

function num(v: unknown, path: string, min = -Infinity, max = Infinity): number {
  if (typeof v !== "number" || !Number.isFinite(v)) fail(path, "is not a finite number");
  if (v < min || v > max) fail(path, `is outside ${min}..${max}`);
  return v;
}

const nullable = <T>(v: unknown, read: (v: unknown) => T): T | null => (v === null ? null : read(v));

function str(v: unknown, path: string): string {
  if (typeof v !== "string") fail(path, "is not a string");
  return v;
}

function contour(v: unknown, path: string): number[] {
  const xs = list(v, path).map((x, i) => num(x, `${path}[${i}]`));
  if (xs.length < 2) fail(path, "has fewer than 2 values");
  return xs;
}

function oneOf<T extends string>(v: unknown, options: readonly T[], path: string): T {
  if (!options.includes(v as T)) fail(path, `is not one of ${options.join(", ")}`);
  return v as T;
}

function frame(v: unknown, path: string): PitchFrame {
  const f = obj(v, path);
  return {
    t_ms: num(f.t_ms, `${path}.t_ms`),
    chao: nullable(f.chao, (c) => num(c, `${path}.chao`)),
    voiced_p: num(f.voiced_p, `${path}.voiced_p`, 0, 1),
  };
}

function delta(v: unknown, path: string): Delta {
  const d = obj(v, path);
  return { kind: oneOf<DeltaKind>(d.kind, DELTA_KINDS, `${path}.kind`), amount: num(d.amount, `${path}.amount`) };
}

function syllable(v: unknown, path: string): ExplainedSyllable {
  const s = obj(v, path);
  const start = num(s.start_ms, `${path}.start_ms`, 0);
  const end = num(s.end_ms, `${path}.end_ms`, start);
  return {
    label: nullable(s.label, (x) => str(x, `${path}.label`)),
    expected: str(s.expected, `${path}.expected`),
    heard: nullable(s.heard, (x) => str(x, `${path}.heard`)),
    p_correct: nullable(s.p_correct, (x) => num(x, `${path}.p_correct`, 0, 1)),
    start_ms: start,
    end_ms: end,
    measured: nullable(s.measured, (x) => contour(x, `${path}.measured`)),
    target: contour(s.target, `${path}.target`),
    deltas: list(s.deltas, `${path}.deltas`).map((d, i) => delta(d, `${path}.deltas[${i}]`)),
    status: oneOf<SyllableStatus>(s.status, SYLLABLE_STATUSES, `${path}.status`),
  };
}

function register(v: unknown, path: string): Register {
  const r = obj(v, path);
  const n = num(r.n_syllables, `${path}.n_syllables`, 0);
  if (!Number.isInteger(n)) fail(`${path}.n_syllables`, "is not an integer");
  return {
    floor_st: num(r.floor_st, `${path}.floor_st`),
    median_st: num(r.median_st, `${path}.median_st`),
    ceil_st: num(r.ceil_st, `${path}.ceil_st`),
    n_syllables: n,
  };
}

export function validateExplanation(value: unknown): Explanation {
  const e = obj(value, "root");
  if (e.schema !== EXPLAIN_SCHEMA) fail("schema", `is not ${EXPLAIN_SCHEMA}`);
  const rank = nullable(e.intended_rank, (r) => num(r, "intended_rank", 1));
  if (rank !== null && !Number.isInteger(rank)) fail("intended_rank", "is not an integer");
  return {
    schema: EXPLAIN_SCHEMA,
    frame_ms: num(e.frame_ms, "frame_ms", Number.MIN_VALUE),
    duration_ms: num(e.duration_ms, "duration_ms", 0),
    pitch: list(e.pitch, "pitch").map((f, i) => frame(f, `pitch[${i}]`)),
    syllables: list(e.syllables, "syllables").map((s, i) => syllable(s, `syllables[${i}]`)),
    overall: nullable(e.overall, (o) => num(o, "overall", 0, 1)),
    intended_rank: rank,
    register_update: register(e.register_update, "register_update"),
  };
}

export function parseExplanation(text: string): Explanation {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (e) {
    throw new ExplanationError(`explanation: not JSON (${(e as Error).message})`);
  }
  return validateExplanation(value);
}
