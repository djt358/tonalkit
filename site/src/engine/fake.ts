// DEV ONLY. A stand-in for the WASM engine so the page works end to end before the engine is
// built. Built in only when TONALKIT_FAKE_ENGINE=1 (build.ts); the page then says so. It
// listens to nothing: results are canned (the 一杯水 fixture) or drawn from the card's targets.

import fixture from "../../../fixtures/spoken-413.explain.json";
import { LANGUAGES, shapeOf } from "../demo/languages";
import { resampleContour } from "../readout/scale";
import type { FakeScenario } from "./protocol";
import type { Delta, EngineModule, ExplainedSyllable, Explanation, PitchFrame } from "./types";

const POINTS = 10;
const r3 = (v: number) => Math.round(v * 1000) / 1000;

interface FakeTarget {
  tone: string;
  label: string | null;
}

function synth(targets: FakeTarget[], accent: string, durationMs: number, scenario: FakeScenario): Explanation {
  const lang = LANGUAGES.find((l) => l.accent === accent) ?? (LANGUAGES[0] as (typeof LANGUAGES)[number]);
  const lead = 150;
  const span = (durationMs - 2 * lead) / targets.length;
  const syllables: ExplainedSyllable[] = targets.map((t, i) => {
    const ctx = { final: i === targets.length - 1, prev: targets[i - 1]?.tone ?? null };
    const target = resampleContour(shapeOf(lang, t.tone, ctx), POINTS);
    const start = lead + i * span + 20;
    const end = lead + (i + 1) * span - 40;
    const advice = scenario === "advice" && i === 0;
    const measured = target.map((v, k) =>
      r3(Math.min(5.3, Math.max(0.8, v + 0.15 * Math.sin(k + i) - (advice ? 1.1 * (1 - k / (POINTS - 1)) : 0)))),
    );
    const deltas: Delta[] = advice ? [{ kind: "StartHigher", amount: 1.1 }] : [];
    if (scenario === "not-measured") {
      return {
        label: t.label,
        expected: t.tone,
        heard: null,
        p_correct: null,
        start_ms: start,
        end_ms: end,
        measured: null,
        target,
        deltas: [],
        status: "not_measured",
      };
    }
    return {
      label: t.label,
      expected: t.tone,
      heard: advice ? null : t.tone,
      p_correct: advice ? 0.46 : 0.86,
      start_ms: start,
      end_ms: end,
      measured,
      target,
      deltas,
      status: "measured",
    };
  });
  const pitch: PitchFrame[] = [];
  for (let t = 0; t < durationMs; t += 10) {
    const s = syllables.find((x) => t >= x.start_ms && t <= x.end_ms);
    const m = s?.measured;
    if (!s || !m) {
      pitch.push({ t_ms: t, chao: null, voiced_p: 0.05 });
      continue;
    }
    const pos = ((t - s.start_ms) / (s.end_ms - s.start_ms)) * (POINTS - 1);
    const k = Math.min(Math.floor(pos), POINTS - 2);
    const v = (m[k] as number) + ((m[k + 1] as number) - (m[k] as number)) * (pos - k);
    pitch.push({ t_ms: t, chao: r3(v + 0.05 * Math.sin(t / 13)), voiced_p: 0.9 });
  }
  const scores = syllables.map((s) => s.p_correct).filter((p): p is number => p !== null);
  return {
    schema: "tonalkit.explain.v1",
    frame_ms: 10,
    duration_ms: durationMs,
    pitch,
    syllables,
    overall: scores.length ? Math.min(...scores) : null,
    intended_rank: scores.length ? 1 : null,
    register_update: { floor_st: 9, median_st: 17.5, ceil_st: 24.3, n_syllables: scores.length },
  };
}

export function fakeEngine(scenario: FakeScenario): EngineModule {
  return {
    default: async () => {},
    analyze: (pcm, rate) => JSON.stringify({ fake: true, duration_ms: Math.max(600, (pcm.length / rate) * 1000) }),
    explain: (analysisJson, _toml, _calib, requestJson) => {
      const { duration_ms } = JSON.parse(analysisJson) as { duration_ms: number };
      const request = JSON.parse(requestJson) as { grading: { accent: string }; intended: { targets: FakeTarget[] } };
      const targets = request.intended.targets;
      const is413 =
        request.grading.accent === "cmn-standard" && targets.map((t) => t.label).join(" ") === "yi bei shui";
      if (scenario === "auto" && is413) return JSON.stringify(fixture);
      return JSON.stringify(
        synth(targets, request.grading.accent, duration_ms, scenario === "auto" ? "good" : scenario),
      );
    },
  };
}
