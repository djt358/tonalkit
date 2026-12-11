// The Explanation the engine's `explain` returns ("tonalkit.explain.v1"): everything the demo
// draws. Copied from the plan's interface (explain-interface.md); validate.ts checks it at the
// worker boundary.

export const EXPLAIN_SCHEMA = "tonalkit.explain.v1";

export const DELTA_KINDS = [
  "StartHigher",
  "StartLower",
  "EndHigher",
  "EndLower",
  "TurnEarlier",
  "TurnLater",
  "WiderRange",
  "NarrowerRange",
] as const;
export type DeltaKind = (typeof DELTA_KINDS)[number];

export const SYLLABLE_STATUSES = ["measured", "partial", "not_measured"] as const;
export type SyllableStatus = (typeof SYLLABLE_STATUSES)[number];

/** One 10 ms pitch frame. `chao` is null where the frame is unvoiced. */
export interface PitchFrame {
  t_ms: number;
  chao: number | null;
  voiced_p: number;
}

export interface Delta {
  kind: DeltaKind;
  amount: number;
}

export interface ExplainedSyllable {
  label: string | null;
  expected: string;
  heard: string | null;
  p_correct: number | null;
  start_ms: number;
  end_ms: number;
  /** Chao values sampled evenly over the syllable; null when it wasn't measured. */
  measured: number[] | null;
  /** The pack's expected contour for this syllable in context, same sampling. */
  target: number[];
  deltas: Delta[];
  status: SyllableStatus;
}

/** A speaker's pitch register, in semitones re 55 Hz, and how many syllables it rests on. */
export interface Register {
  floor_st: number;
  median_st: number;
  ceil_st: number;
  n_syllables: number;
}

export interface Explanation {
  schema: typeof EXPLAIN_SCHEMA;
  frame_ms: number;
  duration_ms: number;
  pitch: PitchFrame[];
  syllables: ExplainedSyllable[];
  overall: number | null;
  intended_rank: number | null;
  /**
   * The register to analyse this speaker's next take with (kept in memory only, and only when
   * `n_syllables > 0`).
   */
  register_update: Register;
}

/** The engine module (wasm-bindgen `--target web` output) as the worker uses it. */
export interface EngineModule {
  default: (input?: unknown) => Promise<unknown>;
  analyze: (pcm: Float32Array, sampleRate: number, registerJson?: string) => string;
  explain: (analysisJson: string, packToml: string, calibJson: string | undefined, requestJson: string) => string;
}
