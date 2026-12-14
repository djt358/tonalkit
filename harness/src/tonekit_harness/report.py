"""The markdown gate report: the S1 verdict, the numbers behind it and every failing clip."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

from .metrics import CA_MIN, WA_MAX

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .clearance import Clearance
    from .evaluate import Result
    from .metrics import Failure, GateMetrics, SentenceAccuracy

_MS_DELTAS = {"TurnEarlier", "TurnLater"}  # the other kinds are in Chao units


def num(x: float | None) -> str:
    if x is None:
        return "n/a"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return f"{x:.3f}"


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|")


def rate(value: float | None, n: int | None, *, missing: str = "n/a (no clips)") -> str:
    """A rate as `0.750 (3/4)` out of `n`; `missing` for None."""
    if value is None:
        return missing
    return f"{value:.3f} ({round(value * n)}/{n})" if n else f"{value:.3f}"


def table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def _delta(kind: str, amount: float) -> str:
    return f"{kind} {amount:.0f} ms" if kind in _MS_DELTAS else f"{kind} {amount:.2f}"


def _deltas(deltas: Sequence[tuple[str, float]]) -> str:
    """The deltas in the order tonalkit returns them: at most two, most significant (by z-score)
    first. They are not re-sorted by amount, which mixes ms with Chao units."""
    return ", ".join(_delta(kind, amount) for kind, amount in deltas) or "none"


NO_GATE = (
    "**No S1 verdict**: this run has no gate clips. A public corpus's sentences are never gate "
    "clips (R121); S1 is measured on the gate pairs of real recordings (spec §9, §13)."
)


def _headline(gate: GateMetrics | None, clearance: Clearance) -> str:
    if gate is None:
        return NO_GATE
    n = len(gate.thresholds)
    if not clearance.verdict:
        return (
            f"**{clearance.label}**: not a gate verdict, because {clearance.reason}. This run measured "
            f"correct-accept {gate.ca:.3f} and wrong-accept {gate.wa:.3f} over {n} gate pairs; "
            "S1 is measured on real recordings the register allows (spec §9, §13)."
        )
    verdict = "PASS" if gate.passed else "FAIL"
    text = (
        f"**S1: {verdict}** (leave-one-pair-out): correct-accept {gate.ca:.3f} "
        f"(needs at least {float(CA_MIN):.2f}), wrong-accept {gate.wa:.3f} "
        f"(needs at most {float(WA_MAX):.2f}), {n} gate pairs."
    )
    broken = []
    if not gate.ca_ok:
        broken.append("correct-accept is below its bound")
    if not gate.wa_ok:
        broken.append("wrong-accept is above its bound")
    if broken:
        text += " " + " and ".join(broken).capitalize() + "."
    return text


def _sentence_rows(sentences: SentenceAccuracy | None) -> list[list[str]]:
    """The sentence diagnostic (R121): syllables heard as the transcript's tone, and clips with no
    score."""
    if sentences is None:
        return []
    return [
        [
            "Sentence tone accuracy (sentence; heard syllables)",
            rate(sentences.accuracy, sentences.heard, missing="n/a (no syllable heard)"),
            "diagnostic",
            "-",
        ],
        [
            "Sentence tone-ID (sentence; measured syllables, not heard counts as wrong)",
            rate(sentences.measured_accuracy, sentences.measured, missing="n/a (no syllable measured)"),
            "diagnostic",
            "-",
        ],
        [
            "Sentence syllables heard (of measured)",
            rate(
                sentences.measured_heard / sentences.measured if sentences.measured else None,
                sentences.measured,
                missing="n/a (no syllable measured)",
            ),
            "diagnostic",
            "-",
        ],
        ["Sentences with no score", f"{sentences.unscored}/{sentences.clips}", "diagnostic", "-"],
    ]


def _sentence_tones_section(sentences: SentenceAccuracy | None, tones: Sequence[str] = ()) -> list[str]:
    """Per expected tone over the sentences' measured syllables (R134): how many, how many heard
    as that tone, and what each was heard as. `tones` are the columns (the pack's inventory);
    a tone heard or expected outside it gets a column after them."""
    if sentences is None or not sentences.measured:
        return []
    seen = {t for (e, h), _ in sentences.confusion for t in (e, h) if t is not None}
    columns = list(tones) + sorted(seen - set(tones))
    counts = dict(sentences.confusion)
    rows = [
        [
            tone,
            measured,
            agreed,
            f"{agreed / measured:.3f}",
            *[counts.get((tone, h), 0) for h in columns],
            counts.get((tone, None), 0),
        ]
        for tone, measured, agreed in sentences.per_tone()
    ]
    header = ["Expected", "Measured", "Heard as expected", "Recall", *columns, "not heard"]
    return [
        "## Sentence tones",
        "",
        "Each measured syllable of the sentences by the tone the transcript gives it (rows) and the "
        "tone tonalkit heard (columns). A syllable is heard only when its most likely tone reaches "
        "the pack's heard_threshold.",
        "",
        *table(header, rows),
        "",
    ]


def _no_gate_table(
    cand_acc: float | None, n_minimal: int | None, sentences: SentenceAccuracy | None
) -> list[str]:
    rows = [
        ["Correct-accept (leave-one-pair-out)", "n/a (no gate pairs)", f"at least {float(CA_MIN):.2f}", "n/a"],
        ["Wrong-accept (leave-one-pair-out)", "n/a (no gate pairs)", f"at most {float(WA_MAX):.2f}", "n/a"],
        ["Candidate-ID accuracy (diag_minimal)", rate(cand_acc, n_minimal), "diagnostic", "-"],
        *_sentence_rows(sentences),
    ]
    return table(["Metric", "Value", "Requirement", "Result"], rows)


def _metrics_table(
    gate: GateMetrics,
    cand_acc: float | None,
    count_rob: float | None,
    n_minimal: int | None,
    n_count: int | None,
    clearance: Clearance,
    sentences: SentenceAccuracy | None = None,
) -> list[str]:
    n = len(gate.thresholds)
    # without a verdict the bounds are not applied: a pass or fail here would be one
    ca_result = ("pass" if gate.ca_ok else "fail") if clearance.verdict else "n/a"
    wa_result = ("pass" if gate.wa_ok else "fail") if clearance.verdict else "n/a"
    rows = [
        [
            "Correct-accept (leave-one-pair-out)",
            f"{gate.ca:.3f} ({gate.correct_accepted}/{n})",
            f"at least {float(CA_MIN):.2f}",
            ca_result,
        ],
        [
            "Wrong-accept (leave-one-pair-out)",
            f"{gate.wa:.3f} ({gate.wrong_accepted}/{n})",
            f"at most {float(WA_MAX):.2f}",
            wa_result,
        ],
        ["Candidate-ID accuracy (diag_minimal)", rate(cand_acc, n_minimal), "diagnostic", "-"],
        ["Count robustness (diag_count)", rate(count_rob, n_count), "diagnostic", "-"],
        ["Median threshold over the held-out pairs", num(gate.median_threshold), "-", "-"],
        [
            "Rank (correct clip outscores its error clip, ties ½)",
            "n/a" if gate.rank is None else f"{gate.rank:.3f} ({gate.ranked:g}/{n})",
            "diagnostic",
            "-",
        ],
        *_sentence_rows(sentences),
    ]
    return table(["Metric", "Value", "Requirement", "Result"], rows)


def _pair_table(gate: GateMetrics) -> list[str]:
    rows = [
        [
            o.pair,
            num(o.theta),
            num(o.correct_overall),
            "accepted" if o.correct_accepted else "rejected",
            num(o.wrong_overall),
            "accepted" if o.wrong_accepted else "rejected",
        ]
        for o in gate.outcomes
    ]
    header = ["Pair", "Held-out θ", "Correct overall", "Correct", "Wrong overall", "Wrong"]
    return table(header, rows)


def _unpaired_section(gate: GateMetrics) -> list[str]:
    """The gate clips `tkh relabel` took out of their pair (R112)."""
    if not gate.unpaired:
        return []
    lines = [
        "## Gate clips outside the pairs",
        "",
        (
            "A listener's relabel left these clips' pairs without one correct and one tone-error "
            "reading (`tkh relabel`, ruling R112). They stay in the corpus for fitting and are not "
            "counted in correct-accept or wrong-accept."
        ),
        "",
    ]
    return lines + [f"- {cid}" for cid in gate.unpaired] + [""]


def _fallback_section(results: Sequence[Result]) -> list[str]:
    """The gate clips with a syllable no nucleus could hold, per speaker: unscored since ruling
    R104 (a reject at every threshold), or, in results from before it, decided by a fallback
    prior."""
    gate = [r for r in results if r.set == "gate"]
    listed = [r for r in gate if r.missing and (r.overall is None or r.decided_by_fallback)]
    if not listed:
        return []
    lines = [
        "## Syllables with no nucleus",
        "",
        (
            "A syllable the card has but the utterance shows nothing for (no nucleus, pitched or "
            "unpitched) has no tone evidence. Such a clip is not scored: it counts as a reject at "
            "every threshold and is never accepted at a prior (ruling R104; before it, the clip's "
            "overall was a fixed fallback p_correct, which said nothing about the tone)."
        ),
        "",
    ]
    for speaker in dict.fromkeys(r.speaker for r in gate):
        mine = [r for r in gate if r.speaker == speaker]
        syllables = [s for r in mine for s in r.syllables]
        missed = sum(s.fallback for s in syllables)
        clips = sum(r in listed for r in mine)
        lines.append(
            f"- {speaker}: {missed} of {len(syllables)} gate syllables had no nucleus; "
            f"{clips} of {len(mine)} clips rest on one"
        )
    return lines + [""] + [f"- {r.id}" for r in listed] + [""]


def _measured_label(s) -> str:
    """How a syllable was measured, for the failure tables."""
    if s.fallback:
        return "no nucleus (fallback)"
    if s.unpitched:
        # Without the calibration's unpitched evidence (no table, or one that rates every tone
        # alike at the syllable's place) nothing was measured (rulings R103, R119).
        return "unpitched (no evidence)" if s.measured == "NotMeasured" else "unpitched (creak evidence)"
    if "CreakyTail" in s.issues:
        return f"{s.measured} (creaky tail)"
    return s.measured


def _failure(f: Failure) -> list[str]:
    r: Result = f.result
    lines = [
        f"### {r.id}",
        "",
        f"- {f.reason}",
        f"- set {r.set}, pair {r.pair or 'none'}, label {r.label}, speaker {r.speaker}",
        f"- overall {num(r.overall)}, intended rank {r.intended_rank}, margin_llr {num(r.margin_llr)}",
        f"- register {r.register_source}; signal issues: {', '.join(r.issues) or 'none'}",
        "",
    ]
    if r.syllables:
        rows = [
            [
                i,
                s.expected,
                s.heard or "-",
                num(s.p_correct),
                num(s.distance),
                _measured_label(s),
                _deltas(s.deltas),
            ]
            for i, s in enumerate(r.syllables, start=1)
        ]
        header = ["#", "Expected", "Heard", "p_correct", "Distance", "Measured", "Top deltas"]
        lines += table(header, rows) + [""]
    return lines


def write(
    path: str | Path,
    gate: GateMetrics | None,
    cand_acc: float | None,
    count_rob: float | None,
    failures: Sequence[Failure],
    *,
    clearance: Clearance,
    n_minimal: int | None = None,
    n_count: int | None = None,
    context: Mapping[str, str] | None = None,
    results: Sequence[Result] = (),
    sentences: SentenceAccuracy | None = None,
    tones: Sequence[str] = ("1", "2", "3", "4", "5"),
) -> None:
    """Write the gate report to `path` (parent directories are created).

    `cand_acc` and `count_rob` are `metrics.candidate_id_accuracy` and `metrics.count_robustness`
    (None when the corpus has no such clips); `n_minimal` and `n_count` are those sets' clip counts,
    shown beside them. `failures` is `metrics.failures(...)`, listed in the order given.
    `clearance` (`clearance.assess`) decides whether the headline is an S1 verdict or says why it
    is not one. `context` (label to text) is printed as a "Run" section. `gate` is None for a run
    with no gate clips (a public corpus's sentences, R121): no verdict, no pairs. `sentences` is
    `metrics.sentence_accuracy` (None without sentence clips); `tones` are the columns of its
    confusion matrix (the pack's inventory). The output depends only on the
    arguments: no timestamps.
    """
    lines = ["# P0 gate report", "", _headline(gate, clearance), ""]
    if context:
        lines += ["## Run", ""] + [f"- {label}: {value}" for label, value in context.items()]
        lines.append("")
    if gate is None:
        lines += ["## Metrics", ""] + _no_gate_table(cand_acc, n_minimal, sentences) + [""]
        lines += _sentence_tones_section(sentences, tones)
        lines += _failures_section(failures)
        _write_lines(path, lines)
        return
    lines += ["## Metrics", ""]
    lines += _metrics_table(gate, cand_acc, count_rob, n_minimal, n_count, clearance, sentences)
    lines += ["", "## Gate pairs", ""]
    lines += ["Each pair is judged at the threshold fitted on the other pairs.", ""]
    lines += _pair_table(gate) + [""]
    lines += _unpaired_section(gate)
    lines += _fallback_section(results)
    lines += _sentence_tones_section(sentences, tones)
    if gate.rejected_none:
        lines += ["## Clips with no score", ""]
        lines += [
            "Tone not checked (no syllable measured, a syllable with no nucleus (see above), or an "
            "unpitched one the calibration has no evidence for: no table, or one that rates every "
            "tone alike, R119); each counts as a reject.",
            "",
        ]
        lines += [f"- {cid}" for cid in gate.rejected_none] + [""]
    lines += _failures_section(failures)
    _write_lines(path, lines)


def _failures_section(failures: Sequence[Failure]) -> list[str]:
    lines = ["## Failures", ""]
    if not failures:
        return lines + ["None.", ""]
    for f in failures:
        lines += _failure(f)
    return lines


def _write_lines(path: str | Path, lines: list[str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
