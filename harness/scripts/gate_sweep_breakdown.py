"""Where a neural gate sweep's gain comes from (R142, R152): per speaker, and whether the scores
separate the two clips of a pair better or only line up better across pairs.

CA and WA use one leave-one-pair-out threshold shared by every pair; pair rank compares only the
two clips inside a pair. Scores that become comparable across words and speakers raise CA − WA
without moving pair rank. Two AUCs tell the cases apart:

- within-pair AUC: the share of pairs whose correct clip outscores its own wrong clip (ties ½),
  which is pair rank with ties counted half;
- cross-pair AUC: the same over every correct clip against every other pair's wrong clip.

A gain in cross-pair AUC with within-pair AUC flat says the evidence calibrates, not separates.
Per sweep and weight it also lists, by speaker, CA, WA and pair rank, and which pairs' accept
decisions changed from weight 0. From harness/, after `neural_gate_sweep.py` has run:

    uv run python scripts/gate_sweep_breakdown.py ~/tonekit-data/reports/nn/gate-sweep \\
        ~/tonekit-data/reports/nn/gate-sweep-full --report ~/tonekit-data/reports/nn/gate-breakdown.md

The report names sessions and pairs: keep it under the data root."""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tonekit_harness import metrics
from tonekit_harness.atomic import write_text_atomic
from tonekit_harness.eval_results import ResultsError, load_results
from tonekit_harness.evaluate import Result

BETA_FILE = re.compile(r"^beta-(?P<beta>[0-9.]+)\.results\.json$")


@dataclass(frozen=True)
class SpeakerRow:
    speaker: str
    pairs: int
    ca: float
    wa: float
    rank: float


@dataclass(frozen=True)
class WeightRow:
    beta: float
    pairs: int
    ca: float
    wa: float
    within_auc: float
    cross_auc: float
    speakers: list[SpeakerRow]
    accepted: dict[str, bool]  # gate clip id -> accepted at its held-out threshold
    speaker_of: dict[str, str]  # gate clip id -> speaker
    wrong: frozenset[str]  # the tone-error clips' ids


def results_of(path: Path) -> list[Result]:
    return [
        Result(c.id, c.set, c.pair, c.label, c.speaker, c.overall, c.intended_rank, c.margin_llr or 0.0,
               [s.syllable() for s in c.syllables], c.register_source, list(c.issues))  # fmt: skip
        for c in load_results(path).clips
    ]


def _score(x: float | None) -> float:
    return -math.inf if x is None else x


def aucs(outcomes: Sequence[metrics.PairOutcome]) -> tuple[float, float]:
    """(within-pair, cross-pair) AUC of correct over wrong scores; no score loses, ties ½."""
    within = sum(metrics.outscores(o.correct_overall, o.wrong_overall) for o in outcomes) / len(outcomes)
    cross = [metrics.outscores(a.correct_overall, b.wrong_overall)
             for i, a in enumerate(outcomes) for j, b in enumerate(outcomes) if i != j]  # fmt: skip
    return within, (sum(cross) / len(cross) if cross else math.nan)


def weight_row(beta: float, results: Sequence[Result]) -> WeightRow:
    gate = metrics.loo_gate(results)
    speaker_of = {r.id: r.speaker for r in results}
    by: dict[str, list[metrics.PairOutcome]] = {}
    for o in gate.outcomes:
        by.setdefault(speaker_of[o.correct_id], []).append(o)
    speakers = [
        SpeakerRow(sp, len(os), sum(o.correct_accepted for o in os) / len(os), sum(o.wrong_accepted for o in os) / len(os),
                   sum(metrics.outscores(o.correct_overall, o.wrong_overall) for o in os) / len(os))
        for sp, os in sorted(by.items())
    ]  # fmt: skip
    within, cross = aucs(gate.outcomes)
    return WeightRow(beta, len(gate.outcomes), gate.ca, gate.wa, within, cross, speakers, gate.accepted,
                     {c: speaker_of[c] for c in gate.accepted}, frozenset(o.wrong_id for o in gate.outcomes))  # fmt: skip


def sweep_rows(where: Path) -> list[WeightRow]:
    files = sorted(((float(m["beta"]), p) for p in where.iterdir() if (m := BETA_FILE.match(p.name))), key=lambda t: t[0])
    if not files or files[0][0] != 0.0:
        raise ResultsError(f"{where}: no beta-0.results.json (run neural_gate_sweep.py first)")
    return [weight_row(beta, results_of(p)) for beta, p in files]


def changed(base: WeightRow, other: WeightRow) -> dict[str, tuple[int, int, int, int]]:
    """By speaker: (correct clips newly accepted, newly rejected, wrong clips newly accepted, newly
    rejected) from `base` to `other`."""
    out: dict[str, list[int]] = {}
    for clip, now in other.accepted.items():
        before = base.accepted.get(clip)
        if before is None or before == now:
            continue
        row = out.setdefault(other.speaker_of[clip], [0, 0, 0, 0])
        row[(2 if clip in other.wrong else 0) + (0 if now else 1)] += 1
    return {k: (v[0], v[1], v[2], v[3]) for k, v in sorted(out.items())}


def report(sweeps: dict[str, list[WeightRow]]) -> str:
    lines = ["# Where the neural gate sweep's gain comes from", "",
             "- CA and WA share one leave-one-pair-out threshold; pair rank and within-pair AUC compare a pair's own "
             "clips; cross-pair AUC compares every correct clip with every other pair's wrong clip",
             "- β is given, not fitted: no row is a verdict", "",
             "| Sweep | β | Pairs | CA | WA | Within-pair AUC | Cross-pair AUC |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for name, rows in sweeps.items():
        lines += [f"| {name} | {r.beta:g} | {r.pairs} | {r.ca:.3f} | {r.wa:.3f} | {r.within_auc:.3f} | {r.cross_auc:.3f} |"
                  for r in rows]  # fmt: skip
    lines += ["", "## By speaker", "", "| Sweep | β | Speaker | Pairs | CA | WA | Pair rank |", "|---|---|---|---|---|---|---|"]
    for name, rows in sweeps.items():
        lines += [f"| {name} | {r.beta:g} | {s.speaker} | {s.pairs} | {s.ca:.3f} | {s.wa:.3f} | {s.rank:.3f} |"
                  for r in rows for s in r.speakers]  # fmt: skip
    lines += ["", "## Accept decisions that changed from β 0", "",
              "| Sweep | β | Speaker | Correct now accepted | Correct now rejected | Wrong now accepted | Wrong now rejected |",
              "|---|---|---|---|---|---|---|"]  # fmt: skip
    for name, rows in sweeps.items():
        for r in rows[1:]:
            for sp, (ca_up, ca_down, wa_up, wa_down) in changed(rows[0], r).items():
                lines.append(f"| {name} | {r.beta:g} | {sp} | {ca_up} | {ca_down} | {wa_up} | {wa_down} |")
    names = list(sweeps)
    if len(names) > 1:
        lines += ["", f"## Against {names[0]} at the same β (pairs whose decisions differ)", "",
                  "| Sweep | β | Pairs differing |", "|---|---|---|"]  # fmt: skip
        first = {r.beta: r for r in sweeps[names[0]]}
        for name in names[1:]:
            for r in sweeps[name]:
                if r.beta in first:
                    differ = sum(first[r.beta].accepted.get(c) != v for c, v in r.accepted.items())
                    lines.append(f"| {name} | {r.beta:g} | {differ} clips |")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("sweeps", nargs="+", type=Path, help="directories neural_gate_sweep.py wrote (the first is the baseline)")
    p.add_argument("--report", required=True, type=Path, help="markdown report (keep it under the data root)")
    args = p.parse_args(argv)
    try:
        sweeps = {}
        for where in args.sweeps:
            sweeps[where.name if where.name not in sweeps else str(where)] = sweep_rows(where)
        text = report(sweeps)
        write_text_atomic(args.report, text)
    except (ResultsError, metrics.MetricsError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
