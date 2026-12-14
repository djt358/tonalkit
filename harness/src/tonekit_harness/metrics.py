"""Gate metrics over evaluation `Result`s.

The P0 gate S1: pick the accept threshold by leave-one-pair-out (LOO) and require correct-accept
at least 0.90 and wrong-accept at most 0.10. The utterance score is `Result.overall`; a clip with
no score (`None`, "tone not checked") is a reject at every threshold. `GateMetrics.rank` is a
diagnostic beside it that needs no threshold.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .evaluate import Result, Syllable

CA_MIN = Fraction(9, 10)  # gate S1: correct-accept at least this ...
WA_MAX = Fraction(1, 10)  # ... and wrong-accept at most this

_FAILURE_SET_ORDER = {"gate": 0, "diag_minimal": 1, "diag_count": 2}


class MetricsError(ValueError):
    """The results cannot be scored (too few gate pairs, a malformed pair, ...)."""


@dataclass(frozen=True)
class PairOutcome:
    """One gate pair judged at the threshold fitted on all the other pairs."""

    pair: str
    theta: float
    correct_id: str
    correct_overall: float | None
    correct_accepted: bool
    wrong_id: str
    wrong_overall: float | None
    wrong_accepted: bool


@dataclass(frozen=True)
class GateMetrics:
    ca: float  # correct clips accepted / all correct clips
    wa: float  # wrong (tone_error) clips accepted / all wrong clips
    thresholds: dict[str, float]  # held-out pair id -> θ fitted on the other pairs; may be ±inf
    rejected_none: list[str]  # clip ids with no score, counted as rejects
    outcomes: list[PairOutcome] = field(default_factory=list)  # sorted by pair id
    # gate clips with no pair, left out of the pairs: a relabel made their pair a half pair (R112)
    unpaired: list[str] = field(default_factory=list)

    @property
    def correct_accepted(self) -> int:
        """How many held-out correct clips were accepted (one per pair at most)."""
        return sum(o.correct_accepted for o in self.outcomes)

    @property
    def wrong_accepted(self) -> int:
        """How many held-out wrong clips were accepted (one per pair at most)."""
        return sum(o.wrong_accepted for o in self.outcomes)

    @property
    def ca_ok(self) -> bool:
        """Correct-accept is at least `CA_MIN`, decided exactly from the counts: the float `ca`
        can sit a rounding error either side of a bound (2/20 as a float is above 1/10)."""
        return Fraction(self.correct_accepted, len(self.outcomes)) >= CA_MIN

    @property
    def wa_ok(self) -> bool:
        """Wrong-accept is at most `WA_MAX`, decided exactly from the counts."""
        return Fraction(self.wrong_accepted, len(self.outcomes)) <= WA_MAX

    @property
    def passed(self) -> bool:
        """Gate S1: both bounds hold."""
        return self.ca_ok and self.wa_ok

    @property
    def median_threshold(self) -> float:
        """The median of the LOO thresholds (the mean of the middle two when there is an even
        number and both are finite, otherwise the lower of them)."""
        ordered = sorted(self.thresholds.values())
        n = len(ordered)
        lower, upper = ordered[(n - 1) // 2], ordered[n // 2]
        if math.isfinite(lower) and math.isfinite(upper):
            return (lower + upper) / 2
        return lower

    @property
    def ranked(self) -> float:
        """How many gate pairs have their correct clip outscoring its tone-error clip, a tie
        counting ½ (`outscores`)."""
        return sum(outscores(o.correct_overall, o.wrong_overall) for o in self.outcomes)

    @property
    def rank(self) -> float | None:
        """The share of gate pairs whose correct clip outscores its tone-error clip, a tie
        counting ½ (`outscores`); None without pairs. It needs no threshold: with 20 to 40 pairs
        the LOO θ can move a lot between runs, and CA and WA move with it, while this does not."""
        return self.ranked / len(self.outcomes) if self.outcomes else None

    @property
    def accepted(self) -> dict[str, bool]:
        """Clip id -> accepted at its held-out threshold, for every gate clip."""
        out: dict[str, bool] = {}
        for o in self.outcomes:
            out[o.correct_id] = o.correct_accepted
            out[o.wrong_id] = o.wrong_accepted
        return out


@dataclass(frozen=True)
class Failure:
    result: Result
    reason: str


def _accepts(score: float | None, theta: float) -> bool:
    return score is not None and score >= theta


def unpaired_gate_clips(results: Sequence[Result]) -> list[str]:
    """The ids of the gate clips with no pair, sorted. `tkh relabel` takes the pair off both clips
    of a gate pair that is no longer one correct and one tone_error reading (an error card read as
    the correct word, say): the clips stay in the corpus for fitting, and the gate grades pairs
    whole, so it leaves them out (ruling R112)."""
    return sorted(r.id for r in results if r.set == "gate" and r.pair is None)


def outscores(correct: float | None, wrong: float | None) -> float:
    """1 when the correct clip scores above the wrong one, ½ for a tie, else 0. A clip with no
    score (None, a reject at every threshold) is below every score, and two such clips tie."""
    c = -math.inf if correct is None else correct
    w = -math.inf if wrong is None else wrong
    return 1.0 if c > w else 0.5 if c == w else 0.0


def _gate_pairs(results: Sequence[Result]) -> list[tuple[str, Result, Result]]:
    """The gate results grouped by pair, as (pair, correct, wrong) sorted by pair id; gate clips
    with no pair are not in a pair (`unpaired_gate_clips`)."""
    by_pair: dict[str, dict[str, Result]] = {}
    for r in results:
        if r.set != "gate" or r.pair is None:
            continue
        if r.label not in ("correct", "tone_error"):
            raise MetricsError(f"gate clip {r.id!r} has label {r.label!r}; expected 'correct' or 'tone_error'")
        slot = by_pair.setdefault(r.pair, {})
        if r.label in slot:
            raise MetricsError(
                f"gate pair {r.pair!r} has more than one {r.label!r} clip ({slot[r.label].id!r} and {r.id!r})"
            )
        slot[r.label] = r
    pairs = []
    for pair in sorted(by_pair):
        slot = by_pair[pair]
        for label in ("correct", "tone_error"):
            if label not in slot:
                raise MetricsError(f"gate pair {pair!r} has no {label!r} clip")
        pairs.append((pair, slot["correct"], slot["tone_error"]))
    return pairs


def _fit_threshold(correct: Sequence[float | None], wrong: Sequence[float | None]) -> float:
    """The θ maximising Youden's J = CA − WA on these (equally many) correct and wrong scores.

    Candidates are -inf, +inf and the midpoints between consecutive sorted unique measured scores;
    a clip is accepted iff its score is at least θ. Ties go to the median of the tied θs, taking
    the lower middle when their number is even.
    """
    measured = sorted({s for s in (*correct, *wrong) if s is not None})
    candidates = [-math.inf, *((a + b) / 2 for a, b in zip(measured, measured[1:])), math.inf]
    # Both lists have the same length, so J's numerator, accepted-correct minus accepted-wrong,
    # ranks θs exactly (integers, no float ties).
    gains = [sum(_accepts(s, theta) for s in correct) - sum(_accepts(s, theta) for s in wrong) for theta in candidates]
    best = max(gains)
    tied = [theta for theta, gain in zip(candidates, gains) if gain == best]
    return tied[(len(tied) - 1) // 2]


def loo_gate(results: Sequence[Result]) -> GateMetrics:
    """Gate S1 over the `gate` results by leave-one-pair-out.

    For each held-out pair, θ is fitted on the other pairs (`_fit_threshold`) and applied to the
    held-out pair. CA and WA aggregate the held-out decisions over all pairs; `passed` is
    CA ≥ 0.90 and WA ≤ 0.10, compared exactly on the counts (`GateMetrics.ca_ok`, `wa_ok`).
    Gate clips with no pair are left out and listed in `unpaired` (R112). Raises `MetricsError`
    for fewer than 2 pairs or a malformed pair.
    """
    pairs = _gate_pairs(results)
    if len(pairs) < 2:
        raise MetricsError(f"leave-one-pair-out needs at least 2 gate pairs; the results have {len(pairs)}")
    outcomes: list[PairOutcome] = []
    for i, (pair, correct, wrong) in enumerate(pairs):
        others = pairs[:i] + pairs[i + 1 :]
        theta = _fit_threshold([c.overall for _, c, _ in others], [w.overall for _, _, w in others])
        outcomes.append(
            PairOutcome(
                pair=pair,
                theta=theta,
                correct_id=correct.id,
                correct_overall=correct.overall,
                correct_accepted=_accepts(correct.overall, theta),
                wrong_id=wrong.id,
                wrong_overall=wrong.overall,
                wrong_accepted=_accepts(wrong.overall, theta),
            )
        )
    n = len(pairs)
    rejected_none = sorted(r.id for _, c, w in pairs for r in (c, w) if r.overall is None)
    return GateMetrics(
        ca=sum(o.correct_accepted for o in outcomes) / n,
        wa=sum(o.wrong_accepted for o in outcomes) / n,
        thresholds={o.pair: o.theta for o in outcomes},
        rejected_none=rejected_none,
        outcomes=outcomes,
        unpaired=unpaired_gate_clips(results),
    )


def _minimal_set_clips(results: Sequence[Result]) -> list[Result]:
    """The `diag_minimal` clips read as their card asks. A minimal-set card is a correct reading
    (R76); one a listener relabelled `tone_error` was said as some other reading, so ranking its
    intended reading first would be the wrong answer (R112)."""
    return [r for r in results if r.set == "diag_minimal" and r.label == "correct"]


def candidate_id_accuracy(results: Sequence[Result]) -> float | None:
    """The fraction of `diag_minimal` clips whose intended reading ranks first, or None if the
    results have no such clip. Clips relabelled as misread are left out (`_minimal_set_clips`)."""
    clips = _minimal_set_clips(results)
    if not clips:
        return None
    return sum(r.intended_rank == 1 for r in clips) / len(clips)


def _count_ok(r: Result, theta: float) -> bool:
    return r.intended_rank == 1 and (r.label != "correct" or _accepts(r.overall, theta))


def count_robustness(results: Sequence[Result], theta: float | None) -> float | None:
    """The fraction of `diag_count` clips ranked first and, for a `correct` clip, scoring at least
    `theta` (normally the median LOO threshold); None if the results have no such clip, or no
    threshold (a run with no gate pairs)."""
    clips = [r for r in results if r.set == "diag_count"]
    if not clips or theta is None:
        return None
    return sum(_count_ok(r, theta) for r in clips) / len(clips)


def has_gate_clips(results: Sequence[Result]) -> bool:
    """Whether the results hold a gate clip. Without one there is no S1 verdict to compute: a
    public corpus's sentences are never gate clips (R121)."""
    return any(r.set == "gate" for r in results)


@dataclass(frozen=True)
class SentenceAccuracy:
    """How tonalkit heard the sentences of public corpora, whose transcripts say what was spoken
    (R121): a diagnostic, never part of a gate.

    `accuracy` is over the syllables tonalkit gave a tone; `measured_accuracy` is native tone-ID
    (R134): over every measured syllable, one with no tone heard counting as wrong. A measured
    syllable is neither `NotMeasured` nor a fallback (R102), whose number is a fixed prior."""

    clips: int
    unscored: int  # sentence clips with no overall (tone not checked)
    syllables: int  # the sentences' syllables
    heard: int  # syllables tonalkit gave a tone (`heard` is not None)
    agreed: int  # ... and the tone is the transcript's
    measured: int = 0  # syllables measured (not `NotMeasured`, not a fallback)
    # ((expected, heard or None), count) over the measured syllables, sorted: no counts of zero
    confusion: tuple[tuple[tuple[str, str | None], int], ...] = ()

    @property
    def accuracy(self) -> float | None:
        """The share of heard syllables heard as the transcript's tone; None if none was heard."""
        return self.agreed / self.heard if self.heard else None

    @property
    def measured_heard(self) -> int:
        """Measured syllables that tonalkit gave a tone."""
        return sum(n for (_, heard), n in self.confusion if heard is not None)

    @property
    def measured_agreed(self) -> int:
        """Measured syllables heard as the transcript's tone."""
        return sum(n for (expected, heard), n in self.confusion if heard == expected)

    @property
    def measured_accuracy(self) -> float | None:
        """Native tone-ID: measured syllables heard as the transcript's tone, over all measured
        syllables; None if none was measured."""
        return self.measured_agreed / self.measured if self.measured else None

    def per_tone(self) -> tuple[tuple[str, int, int], ...]:
        """(expected tone, measured syllables of it, of those heard as it), by tone."""
        totals: dict[str, list[int]] = {}
        for (expected, heard), n in self.confusion:
            t = totals.setdefault(expected, [0, 0])
            t[0] += n
            t[1] += n if heard == expected else 0
        return tuple((tone, m, a) for tone, (m, a) in sorted(totals.items()))


def _is_measured(s: Syllable) -> bool:
    return s.measured != "NotMeasured" and not s.fallback


def sentence_accuracy(results: Sequence[Result]) -> SentenceAccuracy | None:
    """The sentence diagnostic over the `sentence` results; None if there are none."""
    clips = [r for r in results if r.set == "sentence"]
    if not clips:
        return None
    syllables = [s for r in clips for s in r.syllables]
    heard = [s for s in syllables if s.heard is not None]
    measured = [s for s in syllables if _is_measured(s)]
    counts = Counter((s.expected, s.heard) for s in measured)
    return SentenceAccuracy(
        clips=len(clips),
        unscored=sum(r.overall is None for r in clips),
        syllables=len(syllables),
        heard=len(heard),
        agreed=sum(s.heard == s.expected for s in heard),
        measured=len(measured),
        # None (not heard) sorts after every tone
        confusion=tuple(sorted(counts.items(), key=lambda kv: (kv[0][0], kv[0][1] is None, kv[0][1] or ""))),
    )


def _fmt(x: float | None) -> str:
    return "not measured" if x is None else f"{x:.3f}"


def _gate_reason(r: Result, gate: GateMetrics) -> str | None:
    """Why the gate counts `r` against us, or None if its held-out decision was right."""
    if r.pair is None or r.id not in gate.accepted:
        return None
    accepted = gate.accepted[r.id]
    where = f"overall {_fmt(r.overall)}, held-out θ {gate.thresholds[r.pair]:.3f}, pair {r.pair}"
    if r.label == "correct" and not accepted:
        return f"correct clip rejected ({where})"
    if r.label == "tone_error" and accepted:
        return f"tone-error clip accepted ({where})"
    return None


def _diag_reason(r: Result, theta: float | None) -> str | None:
    if r.set == "diag_minimal" and r.label == "correct" and r.intended_rank != 1:
        return f"intended reading ranked {r.intended_rank}, expected rank 1"
    if r.set == "diag_count" and r.intended_rank != 1:
        return f"intended reading ranked {r.intended_rank}, expected rank 1"
    if r.set == "diag_count" and theta is not None and not _count_ok(r, theta):
        return f"overall {_fmt(r.overall)}, below the median threshold {theta:.3f}"
    return None


def failures(results: Sequence[Result], gate: GateMetrics | None, theta: float | None) -> list[Failure]:
    """Every clip the metrics count against us, with why: gate clips misclassified at their
    held-out θ, `diag_minimal` clips whose intended reading did not rank first and `diag_count`
    clips that fail `count_robustness` at `theta` (with no threshold, only those not ranked
    first). Ordered gate, diag_minimal, diag_count, then by pair and clip id, whatever the order
    of `results`. Sentences (R121) are never failures: a diagnostic counts them."""
    out = []
    for r in results:
        reason = _gate_reason(r, gate) if r.set == "gate" and gate is not None else _diag_reason(r, theta)
        if reason is not None:
            out.append(Failure(r, reason))
    out.sort(key=lambda f: (_FAILURE_SET_ORDER[f.result.set], f.result.pair or "", f.result.id))
    return out
