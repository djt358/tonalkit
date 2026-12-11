// The result's entrance: the pitch trace draws left to right, each syllable's region shades in
// as the trace reaches it, the target ghost fades in, and the measured contour draws and settles
// onto it; then the chips and their meters. Nothing moves under prefers-reduced-motion: the
// final state is what the markup already shows.
import type { Readout } from "./render";

export const TRACE_MS = 1100;
const EASE = "cubic-bezier(0.2, 0.8, 0.2, 1)";

export function prefersReducedMotion(): boolean {
  return globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

function play(el: Element | null, frames: Keyframe[], delay: number, duration: number, easing = EASE): void {
  el?.animate(frames, { delay, duration, easing, fill: "backwards" });
}

/** When (ms after the start) syllable i has settled: its chip appears then. */
export function settledAt(r: Readout, i: number): number {
  const s = r.syllables[i];
  return s ? s.at * TRACE_MS + 1000 : 0;
}

export function animateReadout(r: Readout, chips: readonly HTMLElement[], reduce = prefersReducedMotion()): void {
  if (reduce) return;
  play(r.trace, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], 0, TRACE_MS, "cubic-bezier(0.4, 0, 0.2, 1)");
  r.syllables.forEach((s, i) => {
    const t = s.at * TRACE_MS;
    play(s.region, [{ opacity: 0 }, { opacity: 1 }], t, 400);
    play(s.label, [{ opacity: 0 }, { opacity: 1 }], t, 400);
    play(s.ghost, [{ opacity: 0 }, { opacity: 1 }], t + 150, 600);
    play(
      s.measured,
      [
        { strokeDashoffset: 1, transform: "scaleY(0.35)", opacity: 0.3 },
        { strokeDashoffset: 0, transform: "scaleY(1)", opacity: 1 },
      ],
      t + 350,
      750,
    );
    play(
      s.dot,
      [
        { opacity: 0, transform: "scale(0.2)" },
        { opacity: 1, transform: "scale(1)" },
      ],
      t + 1000,
      300,
    );
    for (const a of s.arrows) play(a, [{ opacity: 0 }, { opacity: 1 }], t + 1100, 400);
    const chip = chips[i];
    if (chip) {
      const at = settledAt(r, i);
      play(
        chip,
        [
          { opacity: 0, transform: "translateY(6px)" },
          { opacity: 1, transform: "none" },
        ],
        at,
        450,
      );
      play(chip.querySelector(".meter-fill"), [{ transform: "scaleX(0)" }, {}], at + 150, 700);
    }
  });
}
