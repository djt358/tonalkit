"""`tkh nn spans ENGINE_EXPORT ALIGNED_EXPORT --engine-model DIR [--aligned-model DIR]`: how much
tone accuracy comes back when the syllables are cut at an independent aligner's boundaries
instead of the engine's own (R152).

Both exports come from the same selection, one with `tkh nn export` and one with `--spans-from`.
Every number is over the same rows: the held-out syllables present in both (a clip the aligner's
spans refused, or a syllable empty in either, is in neither count). Each model is scored on each
set of spans, a 2 × 2 table:

- engine model, engine spans: where the pipeline stands;
- engine model, aligned spans: the same weights on other cuts, which mixes a mismatch penalty into
  any gain, so it is shown but never the headline;
- aligned model, aligned spans: trained and scored on the aligner's cuts; its difference from the
  first cell, with a speaker-bootstrap interval, is the answer;
- aligned model, engine spans: the reverse mismatch.

Then the same cells by position in the clip (the diagnosis's strongest slice, R151), and where both
exports recorded spans, how far the two segmentations' boundaries lie apart by syllable index. The
templates' answer comes from the engine's own decode in both exports, so it is the same on every
row. Reports name speakers: keep them under the data root."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..atomic import write_text_atomic
from . import dataset
from .diagnose import INDEX_EDGES, INDEX_NAMES, POSITIONS, bucket, positions
from .evaluate import EvalError, _bootstrap, load_model, rust_posteriors
from .features import SETS

FRAME_MS = 10
FAR_MS = 50  # a boundary this far from the other segmentation's is a different cut, not jitter
LENGTH_EDGES = (5, 10, 15)
LENGTH_NAMES = ("1-4", "5-9", "10-14", "15+")
GEOMETRY_STEPS = 400
GEOMETRY_LR = 0.5
GEOMETRY_L2 = 1e-3


@dataclass(frozen=True)
class Cell:
    model: str  # "engine" or "aligned": the spans the model was trained on
    spans: str  # the spans it is scored on
    accuracy: float
    by_position: dict[str, float | None]
    by_length: dict[str, float | None]  # by the clip's syllable count


@dataclass(frozen=True)
class Boundaries:
    rows: int
    onset_median_ms: float
    offset_median_ms: float
    onset_far: float  # share of rows whose onsets lie more than FAR_MS apart
    offset_far: float
    duration_ratio_median: float  # aligned span length over the engine's
    by_index: list[tuple[str, int, float, float]]  # (index bucket, rows, onset far, offset far)


@dataclass(frozen=True)
class SpanReport:
    split: str
    rows: int
    engine_rows: int
    aligned_rows: int
    speakers: int
    aligned_spans: str
    unaligned: dict[str, int]
    template_accuracy: float
    cells: list[Cell]
    headline: tuple[float, float, float] | None  # aligned/aligned − engine/engine, 95% interval
    mismatch: tuple[float, float, float]  # engine model: aligned spans − engine spans
    boundaries: Boundaries | None
    geometry: dict[str, float]  # span geometry alone, trained on each export's calib rows
    majority: float  # the commonest tone's share of the rows
    length_rows: dict[str, int]


def _rows(s: dataset.SyllableSet, split: str) -> dataset.SyllableSet:
    return s.select(np.flatnonzero((s.split == split) & ~s.synthetic.astype(bool)))


def common_rows(
    engine: dataset.SyllableSet, aligned: dataset.SyllableSet, split: str
) -> tuple[dataset.SyllableSet, dataset.SyllableSet]:
    """The split's real rows present in both exports, in the same order. Raises `ExportError` if
    the two disagree on a row's label or speaker, or on the tones."""
    if engine.meta.tones != aligned.meta.tones:
        raise dataset.ExportError(f"the exports' tones differ: {engine.meta.tones} and {aligned.meta.tones}")
    e, a = _rows(engine, split), _rows(aligned, split)
    at = {(c, int(i)): k for k, (c, i) in enumerate(zip(a.clip.tolist(), a.syllable.tolist(), strict=True))}
    pairs = [(k, at[(c, int(i))]) for k, (c, i) in enumerate(zip(e.clip.tolist(), e.syllable.tolist(), strict=True))
             if (c, int(i)) in at]  # fmt: skip
    if not pairs:
        raise dataset.ExportError(f"the exports share no real rows in split {split!r}: same selection?")
    ei, ai = (np.array(x, int) for x in zip(*pairs, strict=True))
    e, a = e.select(ei), a.select(ai)
    for col in ("label", "speaker"):
        bad = np.flatnonzero(np.asarray(getattr(e, col)) != np.asarray(getattr(a, col)))
        if len(bad):
            k = int(bad[0])
            raise dataset.ExportError(f"the exports disagree on the {col} of {e.clip[k]} syllable {e.syllable[k]}")
    return e, a


def _correct(model_dir: str, rows: dataset.SyllableSet) -> np.ndarray:
    blob, manifest = load_model(model_dir)
    if tuple(manifest["tones"]) != rows.meta.tones:
        raise EvalError(f"{model_dir}: the model's tones {manifest['tones']} are not the export's {list(rows.meta.tones)}")
    try:
        narrowed = rows.narrow(SETS[manifest["features"]])
    except dataset.ExportError as e:
        raise EvalError(f"{model_dir}: {e}") from None
    return rust_posteriors(blob, narrowed).argmax(axis=1) == np.asarray(rows.label)


def boundaries(engine_span: np.ndarray, aligned_span: np.ndarray, syllable: np.ndarray) -> Boundaries | None:
    """How far the aligned spans' edges lie from the engine's, over rows where both recorded one."""
    known = ~((engine_span == dataset.NO_SPAN).all(1) | (aligned_span == dataset.NO_SPAN).all(1))
    if not known.any():
        return None
    e, a, idx = engine_span[known].astype(float), aligned_span[known].astype(float), syllable[known]
    onset = np.abs(a[:, 0] - e[:, 0]) * FRAME_MS
    offset = np.abs(a[:, 1] - e[:, 1]) * FRAME_MS
    ratio = (a[:, 1] - a[:, 0]) / np.maximum(e[:, 1] - e[:, 0], 1)
    keys = bucket(idx, INDEX_EDGES, INDEX_NAMES)
    by_index = [
        (name, int((keys == name).sum()), float((onset[keys == name] > FAR_MS).mean()),
         float((offset[keys == name] > FAR_MS).mean()))
        for name in INDEX_NAMES if (keys == name).any()
    ]  # fmt: skip
    return Boundaries(
        rows=int(known.sum()), onset_median_ms=float(np.median(onset)), offset_median_ms=float(np.median(offset)),
        onset_far=float((onset > FAR_MS).mean()), offset_far=float((offset > FAR_MS).mean()),
        duration_ratio_median=float(np.median(ratio)), by_index=by_index,
    )  # fmt: skip


def geometry_inputs(s: dataset.SyllableSet) -> np.ndarray:
    """Where and how long each syllable is, and nothing of its sound: duration, the pauses before
    and after (the first three scalars, which the spans alone decide), the syllable's index, its
    place in the clip (0 first, 1 last) and its duration over its clip's mean."""
    scalars = np.asarray(s.scalars[:, :3], np.float64)
    clip, idx = np.asarray(s.clip).astype(str), np.asarray(s.syllable, np.float64)
    _, inverse = np.unique(clip, return_inverse=True)
    last = np.zeros(inverse.max() + 1 if len(inverse) else 0)
    np.maximum.at(last, inverse, idx)
    total = np.bincount(inverse, weights=scalars[:, 0])
    count = np.bincount(inverse)
    mean = total / np.maximum(count, 1)
    place = idx / np.maximum(last[inverse], 1)
    rel = scalars[:, 0] / np.maximum(mean[inverse], 1e-6)
    return np.column_stack([scalars, idx, place, rel])


def geometry_classifier(train_x: np.ndarray, train_y: np.ndarray, tones: int):
    """Multinomial logistic regression on standardised inputs, full-batch gradient descent from
    zero: deterministic. Returns a function from inputs to predicted tones."""
    mu, sd = train_x.mean(0), train_x.std(0) + 1e-9
    x = np.column_stack([(train_x - mu) / sd, np.ones(len(train_x))])
    y = np.eye(tones)[train_y]
    w = np.zeros((x.shape[1], tones))
    for _ in range(GEOMETRY_STEPS):
        z = x @ w
        p = np.exp(z - z.max(1, keepdims=True))
        p /= p.sum(1, keepdims=True)
        w -= GEOMETRY_LR * (x.T @ (p - y) / len(x) + GEOMETRY_L2 * w)

    def predict(test_x: np.ndarray) -> np.ndarray:
        xt = np.column_stack([(test_x - mu) / sd, np.ones(len(test_x))])
        return (xt @ w).argmax(1)

    return predict


def _geometry(export: dataset.SyllableSet, rows: dataset.SyllableSet) -> float:
    train_rows = _rows(export, "calib")
    if not len(train_rows):
        raise EvalError("an export has no calib rows to fit the geometry classifier on")
    predict = geometry_classifier(geometry_inputs(train_rows), np.asarray(train_rows.label, int), len(export.meta.tones))
    return float((predict(geometry_inputs(rows)) == np.asarray(rows.label)).mean())


def clip_lengths(s: dataset.SyllableSet) -> np.ndarray:
    """Each row's clip length in syllables: one more than the highest syllable index the export has
    for the clip (a trailing empty span is missed)."""
    clip = np.asarray(s.clip).astype(str)
    _, inverse = np.unique(clip, return_inverse=True)
    last = np.zeros(inverse.max() + 1 if len(inverse) else 0, int)
    np.maximum.at(last, inverse, np.asarray(s.syllable, int))
    return last[inverse] + 1


def compare(
    engine: dataset.SyllableSet,
    aligned: dataset.SyllableSet,
    *,
    engine_model: str,
    aligned_model: str | None = None,
    split: str = "heldout",
) -> SpanReport:
    if split == "calib":
        raise EvalError("calib trained the models: compare on heldout (or dev)")
    if aligned.meta.spans == engine.meta.spans:
        raise EvalError(f"both exports have the same spans ({engine.meta.spans}): export the second with "
                        "--spans-from or --segmentation")  # fmt: skip
    e, a = common_rows(engine, aligned, split)
    where = positions(e.clip, e.syllable)
    split_rows = _rows(engine, split)
    of_clip = dict(zip(split_rows.clip.tolist(), clip_lengths(split_rows).tolist(), strict=True))
    length = bucket(np.array([of_clip[c] for c in e.clip.tolist()]), LENGTH_EDGES, LENGTH_NAMES)
    speakers = np.asarray(e.speaker)

    def cell(model: str, spans: str, ok: np.ndarray) -> Cell:
        by = {p: (float(ok[where == p].mean()) if (where == p).any() else None) for p in POSITIONS}
        by_len = {n: (float(ok[length == n].mean()) if (length == n).any() else None) for n in LENGTH_NAMES}
        return Cell(model, spans, float(ok.mean()), by, by_len)

    ee, ea = _correct(engine_model, e), _correct(engine_model, a)
    cells = [cell("engine", "engine", ee), cell("engine", "aligned", ea)]
    headline = None
    if aligned_model is not None:
        aa, ae = _correct(aligned_model, a), _correct(aligned_model, e)
        cells += [cell("aligned", "aligned", aa), cell("aligned", "engine", ae)]
        headline = (float(aa.mean() - ee.mean()), *_bootstrap(aa, ee, speakers))
    return SpanReport(
        split=split, rows=len(e), engine_rows=len(_rows(engine, split)), aligned_rows=len(_rows(aligned, split)),
        speakers=len(set(speakers.tolist())), aligned_spans=aligned.meta.spans, unaligned=dict(aligned.meta.unaligned),
        template_accuracy=float((np.asarray(e.template) == np.asarray(e.label)).mean()), cells=cells,
        headline=headline, mismatch=(float(ea.mean() - ee.mean()), *_bootstrap(ea, ee, speakers)),
        boundaries=boundaries(np.asarray(e.span), np.asarray(a.span), np.asarray(e.syllable)),
        geometry={"engine": _geometry(engine, e), "aligned": _geometry(aligned, a)},
        majority=float(np.bincount(np.asarray(e.label, int)).max() / len(e)),
        length_rows={n: int((length == n).sum()) for n in LENGTH_NAMES},
    )  # fmt: skip


def _p(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.3f}"


def _d(d: tuple[float, float, float]) -> str:
    return f"{100 * d[0]:+.1f} (95% {100 * d[1]:+.1f} to {100 * d[2]:+.1f})"


def report(r: SpanReport) -> str:
    refused = ", ".join(f"{k} {v}" for k, v in r.unaligned.items()) or "none"
    lines = [
        "# Engine spans against an independent aligner's (R152)",
        "",
        f"- split: {r.split}; {r.rows} syllables of {r.speakers} speakers in both exports "
        f"(engine export {r.engine_rows}, aligned export {r.aligned_rows})",
        f"- aligned spans: {r.aligned_spans}; clips the aligner's spans refused: {refused}",
        f"- templates (engine decode, same on every row): {r.template_accuracy:.3f}",
    ]
    if r.headline is not None:
        lines.append(f"- **answer: aligned model on aligned spans against engine model on engine spans: {_d(r.headline)} points**")
    else:
        lines.append("- no aligned model given: only the mismatch arm below, which is not the answer")
    lines.append(f"- engine model on aligned spans against engine spans (mismatch arm): {_d(r.mismatch)} points")
    lines += ["", "| Model trained on | Scored on | Accuracy | " + " | ".join(POSITIONS) + " |",
              "|---|---|---|" + "---|" * len(POSITIONS)]  # fmt: skip
    for c in r.cells:
        lines.append(f"| {c.model} spans | {c.spans} spans | {c.accuracy:.3f} | "
                     + " | ".join(_p(c.by_position[p]) for p in POSITIONS) + " |")  # fmt: skip
    lines += ["", "## By clip length (syllables)", "",
              "| Model trained on | Scored on | " + " | ".join(f"{n} ({r.length_rows[n]})" for n in LENGTH_NAMES) + " |",
              "|---|---|" + "---|" * len(LENGTH_NAMES)]  # fmt: skip
    for c in r.cells:
        lines.append(f"| {c.model} spans | {c.spans} spans | " + " | ".join(_p(c.by_length[n]) for n in LENGTH_NAMES) + " |")
    lines += [
        "",
        "## Span geometry alone",
        "",
        "A logistic regression on where and how long each syllable is (duration, pauses, index, place in the clip, "
        "duration over the clip's mean), no sound, trained on each export's calib rows. Both segmentations were made "
        "knowing the intended reading, so either could carry the tone in its geometry; a large gap between them "
        "would say one does.",
        "",
        "| Spans | Accuracy | Commonest tone |",
        "|---|---|---|",
        f"| engine | {r.geometry['engine']:.3f} | {r.majority:.3f} |",
        f"| aligned | {r.geometry['aligned']:.3f} | {r.majority:.3f} |",
    ]
    b = r.boundaries
    lines += ["", "## Boundaries", ""]
    if b is None:
        lines.append("Not recorded: an export written before R152 has no spans; export both again to see them.")
    else:
        lines += [
            f"{b.rows} rows. Median distance: onset {b.onset_median_ms:.0f} ms, offset {b.offset_median_ms:.0f} ms. "
            f"More than {FAR_MS} ms apart: onset {b.onset_far:.3f}, offset {b.offset_far:.3f}. "
            f"Median aligned length over engine length: {b.duration_ratio_median:.2f}.",
            "",
            f"| Syllable index | Rows | Onset > {FAR_MS} ms | Offset > {FAR_MS} ms |",
            "|---|---|---|---|",
        ]
        lines += [f"| {n} | {k} | {on:.3f} | {off:.3f} |" for n, k, on, off in b.by_index]
    lines += [
        "",
        "## Reading it",
        "",
        "- The answer is the first cell against the third. A gain there whose interval clears 0 says the engine's "
        "segmentation costs that much; one near 0 says spans are not the cap, which leaves labels and the pitch track.",
        "- If the first-syllable advantage shrinks on aligned spans, part of it was segmentation; if it stays, it is "
        "the syllable's own phonetics (no left coarticulation, the register's onset).",
        "- Boundaries far apart mostly at high indices would mean drift over long sentences; at every index, a "
        "systematic difference in where a syllable is cut (rime against whole syllable).",
    ]
    return "\n".join(lines) + "\n"


def _run(args: argparse.Namespace) -> int:
    try:
        engine = dataset.load(Path(args.engine_export), mmap=True)
        aligned = dataset.load(Path(args.aligned_export), mmap=True)
        r = compare(engine, aligned, engine_model=args.engine_model, aligned_model=args.aligned_model, split=args.split)
        write_text_atomic(Path(args.report), report(r))
    except (EvalError, dataset.ExportError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for c in r.cells:
        print(f"{c.model}-trained model on {c.spans} spans: {c.accuracy:.3f}")
    if r.headline is not None:
        print(f"aligned/aligned against engine/engine: {_d(r.headline)} points")
    print(f"{r.rows} syllables in both; report written to {args.report}")
    return 0


def register(actions) -> None:
    p = actions.add_parser("spans", help="tone accuracy on the engine's spans against an independent aligner's (R152)")
    p.add_argument("engine_export", metavar="ENGINE_EXPORT", help="tkh nn export on the engine's spans")
    p.add_argument("aligned_export", metavar="ALIGNED_EXPORT", help="tkh nn export --spans-from, same selection")
    p.add_argument("--engine-model", required=True, metavar="DIR", help="trained on the engine export")
    p.add_argument("--aligned-model", metavar="DIR", help="trained on the aligned export (without it there is no answer)")
    p.add_argument("--split", default="heldout", choices=("heldout", "dev"), help="default heldout")
    p.add_argument("--report", required=True, help="markdown report (keep it under the data root: it names speakers)")
    p.set_defaults(func=_run)
