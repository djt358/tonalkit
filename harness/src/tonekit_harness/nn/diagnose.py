"""`tkh nn diagnose EXPORT --model DIR --report PATH`: where a model's and the templates' errors
fall on one split, so that what caps tone accuracy can be named before more tuning (R151).

Three explanations predict different patterns, and the export already holds what tells them apart
(nothing is analysed again):

- **Spans** (a syllable's span covers part of a neighbour, or misses its own vowel): errors grow as
  less of the target is voiced and as its duration strays from the speaker's typical syllable,
  depend on position in the clip, and cluster inside clips beyond what each speaker's error rate
  explains (one misplaced boundary shifts the syllables after it).
- **Labels** (the transcript's tone is not the one spoken): errors follow the tone and its
  neighbours, and the model and the templates, which share nothing but the spans, the pitch track
  and the label, agree on the same wrong tone far more often than two independent classifiers
  would.
- **Pitch** (the track or the register misreads the voice): errors follow how much of the target is
  voiced and the shape's f0 confidence, and the speaker.

Agreement against the label is the one pattern that spans and pitch could also cause, since both
classifiers read the same spans and track; a native rater's ear settles it. `--suspects` writes
clips for a `tkh rate` batch, half chosen where the two agree against the label and half at random
for a baseline, and `--rated` reads the rated batches back against each kind of error.

Nothing here is a verdict: the report shows where errors concentrate, not why. It names clips and
speakers, so it lives under the data root like the other reports."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..atomic import write_text_atomic
from . import dataset
from .evaluate import EvalError, load_model, rust_posteriors
from .features import SETS, SPAN_FRAMES, VOICING, FeatureSet

CATEGORIES = ("both right", "model wrong", "templates wrong", "agree wrong", "differ wrong")
VOICED_EDGES = (0.25, 0.5, 0.75)
VOICED_NAMES = ("0-0.25", "0.25-0.5", "0.5-0.75", "0.75-1")
DURATION_EDGES = (0.5, 0.8, 1.25, 2.0)
DURATION_NAMES = ("<0.5", "0.5-0.8", "0.8-1.25", "1.25-2", ">2")
CONFIDENCE_EDGES = (0.25, 0.5, 0.75)
INDEX_EDGES = (3, 6, 10, 15)
INDEX_NAMES = ("0-2", "3-5", "6-9", "10-14", "15+")
POSITIONS = ("only", "first", "middle", "last")
DURATION, F0_CONFIDENCE = 0, 9  # scalar columns (tonalkit_nn::features)
NO_NEIGHBOUR = -1
DEFAULT_SUSPECTS = 24  # AISHELL-3 clips run 10 to 15 syllables: about 300 for the rater


class DiagnoseError(ValueError):
    """A diagnosis that may not or cannot run."""


@dataclass(frozen=True)
class SliceRow:
    name: str
    n: int
    model: float  # accuracy in the slice
    templates: float


@dataclass(frozen=True)
class Rated:
    n: int  # syllables the rater gave a tone
    rater_label: int  # ... matching the label
    rater_model: int
    rater_templates: int


@dataclass
class Diagnosis:
    split: str
    model_name: str
    features: str
    tones: tuple[str, ...]
    label: np.ndarray
    model: np.ndarray
    template: np.ndarray  # NOT_HEARD where the templates heard nothing
    clip: np.ndarray
    syllable: np.ndarray
    speaker: np.ndarray
    category: np.ndarray
    slices: dict[str, list[SliceRow]] = field(default_factory=dict)
    agreement: tuple[float, float] = (0.0, 0.0)  # observed, expected under independent errors
    agreement_by_tone: dict[str, tuple[int, float, float]] = field(default_factory=dict)  # n, obs, exp
    dispersion: dict[str, float | None] = field(default_factory=dict)
    context_next: list[list[tuple[int, float]]] = field(default_factory=list)  # [said][next or end]
    context_prev: list[list[tuple[int, float]]] = field(default_factory=list)
    rated: dict[str, Rated] | None = None

    @property
    def n(self) -> int:
        return len(self.label)

    @property
    def model_accuracy(self) -> float:
        return float((self.model == self.label).mean())

    @property
    def template_accuracy(self) -> float:
        return float((self.template == self.label).mean())


# ---- the pieces ---------------------------------------------------------------------------------


def voiced_fraction(features: np.ndarray, fs: FeatureSet) -> np.ndarray:
    """The share of the target block's frames that carry a pitch."""
    lo = fs.context * SPAN_FRAMES
    return (np.asarray(features[:, VOICING, lo : lo + SPAN_FRAMES]) > 0).mean(axis=1)


def positions(clip: np.ndarray, syllable: np.ndarray) -> np.ndarray:
    """Each row's place among its clip's rows: only, first, middle or last (by syllable index)."""
    out = np.empty(len(clip), dtype=object)
    lo: dict[str, int] = {}
    hi: dict[str, int] = {}
    for c, s in zip(clip.tolist(), syllable.tolist(), strict=True):
        lo[c] = min(lo.get(c, s), s)
        hi[c] = max(hi.get(c, s), s)
    for i, (c, s) in enumerate(zip(clip.tolist(), syllable.tolist(), strict=True)):
        if lo[c] == hi[c]:
            out[i] = "only"
        elif s == lo[c]:
            out[i] = "first"
        elif s == hi[c]:
            out[i] = "last"
        else:
            out[i] = "middle"
    return out.astype(str)


def neighbours(clip: np.ndarray, syllable: np.ndarray, label: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The labels of the syllables just before and after each row in its clip, or `NO_NEIGHBOUR`
    where that syllable has no row (the clip's edge, or an empty span)."""
    at = {(c, s): int(t) for c, s, t in zip(clip.tolist(), syllable.tolist(), label.tolist(), strict=True)}
    prev = np.array([at.get((c, s - 1), NO_NEIGHBOUR) for c, s in zip(clip.tolist(), syllable.tolist(), strict=True)])
    nxt = np.array([at.get((c, s + 1), NO_NEIGHBOUR) for c, s in zip(clip.tolist(), syllable.tolist(), strict=True)])
    return prev.astype(np.int64), nxt.astype(np.int64)


def categories(label: np.ndarray, model: np.ndarray, template: np.ndarray) -> np.ndarray:
    m_ok, t_ok = model == label, template == label
    out = np.where(m_ok & t_ok, "both right", "")
    out = np.where(~m_ok & t_ok, "model wrong", out)
    out = np.where(m_ok & ~t_ok, "templates wrong", out)
    out = np.where(~m_ok & ~t_ok & (model == template), "agree wrong", out)
    return np.where(~m_ok & ~t_ok & (model != template), "differ wrong", out)


def dispersion(errors: np.ndarray, clip: np.ndarray, group: np.ndarray) -> float | None:
    """How much more clip error counts vary than independent errors would, given each group's
    (speaker's) own error rate: 1 for independent errors, above 1 when errors cluster in clips.
    `None` when every group is all right or all wrong (nothing to explain)."""
    errors = errors.astype(float)
    rate = {g: errors[group == g].mean() for g in np.unique(group)}
    p = np.array([rate[g] for g in group.tolist()])
    expected_var = 0.0
    sq = 0.0
    for c in np.unique(clip):
        rows = clip == c
        expected_var += float((p[rows] * (1 - p[rows])).sum())
        sq += float((errors[rows].sum() - p[rows].sum()) ** 2)
    return None if expected_var == 0 else sq / expected_var


def agreement_against_label(label: np.ndarray, model: np.ndarray, template: np.ndarray, tones: int) -> tuple[float, float]:
    """The share of rows where both are wrong with the same tone, and the share expected if their
    errors were independent given the label (from each one's confusion row)."""
    n = len(label)
    if n == 0:
        return 0.0, 0.0
    observed = float(((model != label) & (model == template)).mean())
    expected = 0.0
    for t in range(tones):
        rows = label == t
        if not rows.any():
            continue
        pm = np.bincount(model[rows], minlength=tones)[:tones] / rows.sum()
        tv = template[rows]
        pt = np.bincount(tv[tv >= 0], minlength=tones)[:tones] / rows.sum()
        wrong = np.arange(tones) != t
        expected += float((pm[wrong] * pt[wrong]).sum()) * rows.sum() / n
    return observed, expected


def bucket(values: np.ndarray, edges: Sequence[float], names: Sequence[str] | None = None) -> np.ndarray:
    """Each value's bucket name (`names` has one more entry than `edges`; a value on an edge goes up)."""
    if names is None:
        bounds = [0.0, *edges, 1.0]
        names = [f"{bounds[i]:g}-{bounds[i + 1]:g}" for i in range(len(bounds) - 1)]
    return np.asarray(names)[np.digitize(values, edges, right=False)]


def _slice(keys: np.ndarray, order: Sequence[str], m_ok: np.ndarray, t_ok: np.ndarray) -> list[SliceRow]:
    out = []
    for k in order:
        rows = keys == k
        if rows.any():
            out.append(SliceRow(k, int(rows.sum()), float(m_ok[rows].mean()), float(t_ok[rows].mean())))
    return out


def _context(label: np.ndarray, other: np.ndarray, ok: np.ndarray, tones: int) -> list[list[tuple[int, float]]]:
    table = []
    for t in range(tones):
        row = []
        for o in [*range(tones), NO_NEIGHBOUR]:
            rows = (label == t) & (other == o)
            row.append((int(rows.sum()), float(ok[rows].mean()) if rows.any() else float("nan")))
        table.append(row)
    return table


# ---- the diagnosis ------------------------------------------------------------------------------


def diagnose(s: dataset.SyllableSet, model_dir: str | Path, *, split: str = "heldout") -> Diagnosis:
    if split == "calib":
        raise DiagnoseError("calib trained the templates and the model: diagnose heldout (or dev, or gate)")
    if split not in dataset.SPLITS:
        raise DiagnoseError(f"unknown split {split!r}")
    try:
        blob, manifest = load_model(model_dir)
    except EvalError as e:
        raise DiagnoseError(str(e)) from None
    tones = s.meta.tones
    if tuple(manifest["tones"]) != tones:
        raise DiagnoseError(f"{model_dir}: the model's tones {manifest['tones']} are not the export's {list(tones)}")
    fs = SETS[manifest["features"]]
    rows = s.select(np.flatnonzero((s.split == split) & ~s.synthetic.astype(bool)))
    if not len(rows):
        raise DiagnoseError(f"the export has no real rows in split {split!r}")
    try:
        rows = rows.narrow(fs)
    except dataset.ExportError as e:
        raise DiagnoseError(f"{model_dir}: {e}") from None
    try:
        model = rust_posteriors(blob, rows).argmax(axis=1)
    except EvalError as e:
        raise DiagnoseError(str(e)) from None
    label = np.asarray(rows.label, np.int64)
    template = np.asarray(rows.template, np.int64)
    clip, syllable, speaker = np.asarray(rows.clip), np.asarray(rows.syllable), np.asarray(rows.speaker)
    m_ok, t_ok = model == label, template == label
    d = Diagnosis(split, str(model_dir), fs.id, tones, label, model, template, clip, syllable, speaker,
                  categories(label, model, template))  # fmt: skip

    scalars = np.asarray(rows.scalars)
    duration = scalars[:, DURATION]
    median = {sp: float(np.median(duration[speaker == sp])) for sp in np.unique(speaker)}
    ratio = duration / np.maximum([median[sp] for sp in speaker.tolist()], 1e-6)
    d.slices = {
        "tone said": _slice(np.asarray(tones)[label], tones, m_ok, t_ok),
        "target voiced": _slice(bucket(voiced_fraction(rows.features, fs), VOICED_EDGES, VOICED_NAMES), VOICED_NAMES, m_ok, t_ok),
        "duration / speaker median": _slice(bucket(ratio, DURATION_EDGES, DURATION_NAMES), DURATION_NAMES, m_ok, t_ok),
        "f0 confidence": _slice(bucket(scalars[:, F0_CONFIDENCE], CONFIDENCE_EDGES, VOICED_NAMES), VOICED_NAMES, m_ok, t_ok),
        "position": _slice(positions(clip, syllable), POSITIONS, m_ok, t_ok),
        "syllable index": _slice(bucket(syllable, INDEX_EDGES, INDEX_NAMES), INDEX_NAMES, m_ok, t_ok),
    }  # fmt: skip
    d.agreement = agreement_against_label(label, model, template, len(tones))
    for i, t in enumerate(tones):
        sel = label == i
        if sel.any():
            obs, exp = agreement_against_label(label[sel], model[sel], template[sel], len(tones))
            d.agreement_by_tone[t] = (int(sel.sum()), obs, exp)
    one = np.zeros(len(label)).astype(str)
    d.dispersion = {
        "model, within speaker": dispersion(~m_ok, clip, speaker),
        "templates, within speaker": dispersion(~t_ok, clip, speaker),
        "model, ignoring speaker": dispersion(~m_ok, clip, one),
    }
    prev, nxt = neighbours(clip, syllable, label)
    d.context_next = _context(label, nxt, m_ok, len(tones))
    d.context_prev = _context(label, prev, m_ok, len(tones))
    return d


# ---- the listening sample -----------------------------------------------------------------------


def suspect_clips(d: Diagnosis, n: int, *, seed: int = 0) -> list[str]:
    """Up to `n` clips for a rater: half those with the most syllables where the model and the
    templates agree against the label (ties broken by a seeded shuffle), half drawn at random from
    the rest, so the rater's agreement with the labels has a baseline."""
    rng = np.random.default_rng(seed)
    clips = sorted(set(d.clip.tolist()))
    rng.shuffle(clips)
    agree = {c: 0 for c in clips}
    for c, k in zip(d.clip.tolist(), d.category.tolist(), strict=True):
        if k == "agree wrong":
            agree[c] += 1
    ranked = sorted((c for c in clips if agree[c] > 0), key=lambda c: -agree[c])  # stable: keeps the shuffle
    take = ranked[: (n + 1) // 2]
    rest = [c for c in clips if c not in set(take)]
    return take + rest[: n - len(take)]


def rated(d: Diagnosis, batches: Sequence[Path]) -> dict[str, Rated]:
    """What a rater heard on the diagnosed syllables of rated `tkh rate` batches, by kind of error.
    A syllable the rater could not tell or left unanswered is left out, as is one with no row here
    (an empty span)."""
    index = {(c, int(s)): i for i, (c, s) in enumerate(zip(d.clip.tolist(), d.syllable.tolist(), strict=True))}
    counts = {k: [0, 0, 0, 0] for k in CATEGORIES}
    for b in batches:
        b = Path(b)
        try:
            key = json.loads((b / "key.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise DiagnoseError(f"{b}: cannot read the batch key: {e}") from None
        try:
            answers = json.loads((b / "answers.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise DiagnoseError(f"{b}: no answers yet; read the rater's file in with tkh rate import first") from None
        except (OSError, ValueError) as e:
            raise DiagnoseError(f"{b}: cannot read the answers: {e}") from None
        heard_by_n = {str(a["n"]): a["tones"] for a in answers.get("answers", [])}
        for n, entry in key["clips"].items():
            clip = f"{key['corpus']}/{entry['clip']}"
            if not any((clip, s) in index for s in range(len(entry["tones"]))):
                raise DiagnoseError(f"{b}: clip {clip} is not in this split of the export")
            for s, (said, heard) in enumerate(zip(entry["tones"], heard_by_n.get(n, []), strict=False)):
                i = index.get((clip, s))
                if i is None:
                    continue
                if d.tones[d.label[i]] != said:
                    raise DiagnoseError(f"{b}: clip {clip} syllable {s}: the batch's tones say {said}, the export {d.tones[d.label[i]]}")
                if heard is None or heard not in d.tones:
                    continue
                c = counts[str(d.category[i])]
                h = d.tones.index(heard)
                c[0] += 1
                c[1] += int(h == d.label[i])
                c[2] += int(h == d.model[i])
                c[3] += int(h == d.template[i])
    return {k: Rated(*v) for k, v in counts.items()}


# ---- the report ---------------------------------------------------------------------------------


def _p(v: float) -> str:
    return "n/a" if np.isnan(v) else f"{v:.3f}"


def report(d: Diagnosis) -> str:
    t = d.tones
    lines = [
        "# Where the tone errors fall",
        "",
        f"- split: {d.split} ({d.n} real syllables); model {Path(d.model_name).name} on {d.features}: "
        f"{d.model_accuracy:.3f}; templates {d.template_accuracy:.3f}",
        "- not a verdict: each table shows where errors concentrate. Spans, labels and pitch each predict "
        "their own pattern (R151); read them together, then let a rater's ear settle labels.",
        "",
        "## Agreement against the label",
        "",
        "The model and the templates share only the spans, the pitch track and the label. Wrong the same way "
        "far more often than independent errors would be points at one of those, most directly the label.",
        "",
        "| | Rows | Both wrong, same tone | Expected if independent | Ratio |",
        "|---|---|---|---|---|",
    ]
    obs, exp = d.agreement
    lines.append(f"| all | {d.n} | {obs:.3f} | {exp:.3f} | {obs / exp if exp else float('nan'):.1f} |")
    for tone, (n, o, e) in d.agreement_by_tone.items():
        lines.append(f"| said {tone} | {n} | {o:.3f} | {e:.3f} | {o / e if e else float('nan'):.1f} |")
    lines += ["", "| Said | " + " | ".join(CATEGORIES) + " |", "|---|" + "---|" * len(CATEGORIES)]
    for i, tone in enumerate(t):
        sel = d.label == i
        lines.append(f"| {tone} | " + " | ".join(str(int((d.category[sel] == k).sum())) for k in CATEGORIES) + " |")

    def table(title: str, note: str, names: Sequence[str]) -> None:
        nonlocal lines
        lines += ["", title, "", note, ""]
        for name in names:
            lines += [f"| {name} | Rows | Share | Model | Templates |", "|---|---|---|---|---|"]
            lines += [f"| {r.name} | {r.n} | {r.n / d.n:.3f} | {r.model:.3f} | {r.templates:.3f} |" for r in d.slices[name]]
            lines.append("")
        lines.pop()

    table("## Span quality", "Spans predict accuracy falling with the voiced share of the target and with a duration far "
          "from the speaker's typical syllable; pitch predicts the voiced share and f0 confidence.",
          ["target voiced", "duration / speaker median", "f0 confidence"])  # fmt: skip
    table("## Position in the clip", "Spans drift: a boundary misplaced early shifts the syllables after it, so accuracy "
          "would fall with the index. Phrase-final lowering would show at the last syllable.",
          ["position", "syllable index"])  # fmt: skip
    lines += ["", "## Errors clustered in clips", "",
              "Variance of each clip's error count over what independent errors at the speaker's own rate give: 1 is "
              "no clustering; well above 1 says whole clips go wrong together, as a misaligned clip would.", "",
              "| Errors | Dispersion |", "|---|---|"]  # fmt: skip
    lines += [f"| {k} | {'n/a' if v is None else f'{v:.2f}'} |" for k, v in d.dispersion.items()]
    for title, tab in (("next", d.context_next), ("previous", d.context_prev)):
        lines += ["", f"## Context: model accuracy by the {title} syllable's tone", "",
                  "Labels predict errors tied to a context (an unmarked sandhi, a neutral tone after a given tone). "
                  "Cells: accuracy (rows); 'none' is a clip edge or an empty span.", "",
                  f"| Said \\ {title} | " + " | ".join([*t, "none"]) + " |", "|---|" + "---|" * (len(t) + 1)]  # fmt: skip
        for i, tone in enumerate(t):
            lines.append(f"| {tone} | " + " | ".join(f"{_p(a)} ({n})" for n, a in tab[i]) + " |")
    lines += ["", "## What to listen to", "",
              "`--suspects` lists clips for `tkh rate make --clips`: half with the most syllables where both classifiers "
              "agree against the label, half at random. Every syllable of a rated clip counts below, so the random half "
              "gives the rater's agreement with the labels on ordinary syllables. If the rater sides with the label on "
              "the agreed errors, the inputs (spans or pitch) mislead both classifiers; if they side with the "
              "classifiers, the labels are wrong there."]  # fmt: skip
    if d.rated is not None:
        lines += ["", "| Kind | Rated | Rater = label | Rater = model | Rater = templates |", "|---|---|---|---|---|"]
        for k in CATEGORIES:
            r = d.rated[k]
            shares = ["n/a" if r.n == 0 else f"{v / r.n:.2f}" for v in (r.rater_label, r.rater_model, r.rater_templates)]
            lines.append(f"| {k} | {r.n} | " + " | ".join(shares) + " |")
    return "\n".join(lines) + "\n"


# ---- the CLI ------------------------------------------------------------------------------------


def _run(args: argparse.Namespace) -> int:
    try:
        s = dataset.load(Path(args.export), mmap=True)
        d = diagnose(s, args.model, split=args.split)
        if args.rated:
            d.rated = rated(d, [Path(p) for p in args.rated])
        write_text_atomic(Path(args.report), report(d))
        clips = suspect_clips(d, args.suspect_clips, seed=args.seed) if args.suspects else []
        if args.suspects:
            write_text_atomic(Path(args.suspects), "".join(f"{c}\n" for c in clips))
    except (DiagnoseError, dataset.ExportError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    obs, exp = d.agreement
    print(f"{d.split}: {d.n} syllables; model {d.model_accuracy:.3f}, templates {d.template_accuracy:.3f}; "
          f"both wrong the same way {obs:.3f} (independent errors: {exp:.3f})\n  report: {args.report}")  # fmt: skip
    if args.suspects:
        corpus = clips[0].split("/", 1)[0] if clips else "<corpus>"
        print(f"  {len(clips)} clips to rate: {args.suspects}\n"
              f"  then: uv run tkh rate make --corpus {corpus} --rater <code> --clips {args.suspects} --size {len(clips)}")  # fmt: skip
    return 0


def register(actions) -> None:
    p = actions.add_parser("diagnose", help="where a model's and the templates' errors fall: spans, labels or pitch (R151)")
    p.add_argument("export", metavar="EXPORT", help="the directory tkh nn export wrote")
    p.add_argument("--model", required=True, metavar="DIR", help="a directory tkh nn train wrote")
    p.add_argument("--split", default="heldout", choices=("heldout", "dev", "gate"), help="default heldout")
    p.add_argument("--report", required=True, help="markdown report to write (keep it under the data root: it names clips)")
    p.add_argument("--suspects", metavar="FILE", help="write clip ids for a rater batch (tkh rate make --clips)")
    p.add_argument("--suspect-clips", type=int, default=DEFAULT_SUSPECTS, help=f"clips to list (default {DEFAULT_SUSPECTS})")
    p.add_argument("--seed", type=int, default=0, help="the random half of the clip list (default 0)")
    p.add_argument("--rated", action="append", metavar="BATCH_DIR",
                   help="a rated tkh rate batch (after tkh rate import) to read against each kind of error; repeatable")  # fmt: skip
    p.set_defaults(func=_run)
