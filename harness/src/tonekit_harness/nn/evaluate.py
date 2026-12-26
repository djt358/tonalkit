"""`tkh nn eval EXPORT --model DIR [--model DIR ...] --report PATH`: trained weights against the
fitted templates, on the same syllables (R141).

- The rows are one split's (default `heldout`; never `calib`, which trained both the templates
  and the model; `dev` is allowed but labelled, since it chose the epoch kept). The headline is
  real rows only; the split's synthetic rows, if any, are scored apart.
- The model runs through `tonalkit_py.nn_forward`: the Rust forward pass that would ship, not
  the trainer's numpy one, whose agreement with it is checked and reported.
- The templates' answer is what the export recorded: the fitted pack's argmax tone, a syllable it
  heard nothing in counting as wrong (as in the native baseline, R136).
- One row per model, with its data mix (real, synthetic, mixed), so ablations read side by side;
  the delta's 95% interval comes from resampling speakers (seeded, so it is reproducible).
- The verdict is the AISHELL-3 half of R139's bar: at least 5 points of syllable tone accuracy
  over the fitted templates. The other half (a lower wrong-accept rate on the volunteer gate,
  with the fusion weight fitted) needs the model wired into fusion, which is not done here."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tonalkit_py

from ..atomic import write_text_atomic
from . import dataset, net, safetensors
from .features import SETS
from .train import MANIFEST, MODEL_SCHEMA, WEIGHTS

BAR = 0.05
PARITY_TOLERANCE = 1e-5
PARITY_ROWS = 256
FORWARD_BATCH = 1024
BOOTSTRAP = 1000
BOOTSTRAP_SEED = 0


class EvalError(ValueError):
    """An evaluation that may not or cannot run."""


@dataclass(frozen=True)
class Scored:
    accuracy: float
    per_tone: dict[str, float | None]
    speakers: tuple[int, float, float, float]  # (speakers, min, median, max) of per-speaker accuracy


@dataclass(frozen=True)
class ModelScore(Scored):
    name: str = ""
    data_mix: str = ""
    synthetic_train_rows: int = 0
    train_rows: int = 0
    delta: float = 0.0
    delta_ci: tuple[float, float] = (0.0, 0.0)
    speakers_better: int = 0
    confusion: list[list[int]] = field(default_factory=list)
    parity_max_diff: float = 0.0
    synthetic_accuracy: float | None = None
    clears: bool = False
    verdict: str = ""
    features: str = "tone-features-v1"  # the feature set it reads (R150)
    # against the first model, on the same rows: (delta, 95% low, 95% high) over speaker resamples
    vs_first: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class EvalReport:
    split: str
    rows: int
    synthetic_rows: int
    bar: float
    export: dataset.ExportMeta
    template: Scored
    models: list[ModelScore]


def clears(delta: float, bar: float) -> bool:
    return delta >= bar


def _verdict(delta: float, bar: float) -> str:
    points = f"{100 * delta:+.1f} points"
    if clears(delta, bar):
        return (
            f"{points}: clears the AISHELL-3 bar (+{100 * bar:.0f}); before it is wired into fusion it must also lower "
            "the volunteer gate's wrong-accept rate with the fusion weight fitted (R139)"
        )
    return f"{points}: does not clear the AISHELL-3 bar (+{100 * bar:.0f}); the templates stay the only evidence"


def _scored(correct: np.ndarray, labels: np.ndarray, speakers: np.ndarray, tones: tuple[str, ...]) -> Scored:
    per_tone = {t: (float(correct[labels == i].mean()) if (labels == i).any() else None) for i, t in enumerate(tones)}
    by = [float(correct[speakers == s].mean()) for s in sorted(set(speakers.tolist()))]
    return Scored(float(correct.mean()), per_tone, (len(by), min(by), statistics.median(by), max(by)))


def _bootstrap(model_ok: np.ndarray, template_ok: np.ndarray, speakers: np.ndarray) -> tuple[float, float]:
    """The 2.5th and 97.5th percentiles of the delta over speaker resamples."""
    names = sorted(set(speakers.tolist()))
    index = {s: i for i, s in enumerate(names)}
    sid = np.array([index[s] for s in speakers.tolist()])
    m = np.bincount(sid, weights=model_ok.astype(float), minlength=len(names))
    t = np.bincount(sid, weights=template_ok.astype(float), minlength=len(names))
    n = np.bincount(sid, minlength=len(names)).astype(float)
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    draws = rng.integers(0, len(names), (BOOTSTRAP, len(names)))
    deltas = (m[draws].sum(1) - t[draws].sum(1)) / n[draws].sum(1)
    lo, hi = np.percentile(deltas, [2.5, 97.5])
    delta = (m.sum() - t.sum()) / n.sum()
    return float(min(lo, delta)), float(max(hi, delta))


def load_model(where: str | Path) -> tuple[bytes, dict]:
    where = Path(where)
    try:
        manifest = json.loads((where / MANIFEST).read_text(encoding="utf-8"))
        blob = (where / WEIGHTS).read_bytes()
    except FileNotFoundError as e:
        raise EvalError(f"{where}: not a trained model (no {Path(e.filename).name}; no manifest or weights)") from None
    except (OSError, json.JSONDecodeError) as e:
        raise EvalError(f"{where}: cannot read the model: {e}") from e
    if manifest.get("schema") != MODEL_SCHEMA or manifest.get("features") not in SETS:
        raise EvalError(f"{where}: manifest is not a {MODEL_SCHEMA} model on a known feature set ({', '.join(SETS)})")
    if hashlib.sha256(blob).hexdigest() != manifest.get("weights_sha256"):
        raise EvalError(f"{where}: the weights do not match the manifest's weights_sha256")
    return blob, manifest


def _inputs(features: np.ndarray, scalars: np.ndarray) -> str:
    return json.dumps(
        [{"features": f.reshape(-1).tolist(), "target": (f[4] > 0.5).tolist(), "scalars": s.tolist()}
         for f, s in zip(features, scalars, strict=True)]  # fmt: skip
    )


def rust_posteriors(blob: bytes, s: dataset.SyllableSet) -> np.ndarray:
    out = []
    for start in range(0, len(s), FORWARD_BATCH):
        f = np.asarray(s.features[start : start + FORWARD_BATCH], np.float32)
        sc = np.asarray(s.scalars[start : start + FORWARD_BATCH], np.float32)
        try:
            out.extend(r["posterior"] for r in json.loads(tonalkit_py.nn_forward(blob, _inputs(f, sc))))
        except ValueError as e:
            raise EvalError(f"the Rust forward pass refused the model: {e}") from e
    return np.array(out, np.float32).reshape(len(s), -1)


def _parity(blob: bytes, manifest: dict, s: dataset.SyllableSet, rust: np.ndarray) -> float:
    params, _ = safetensors.decode(blob)
    sh = manifest["shape"]
    shape = net.Shape(
        tuple(tuple(c) for c in sh["convs"]), sh["hidden"], tuple(manifest["tones"]), sh["targets"], manifest["features"]
    )
    n = min(PARITY_ROWS, len(s))
    ours = net.predict(shape, params, np.asarray(s.features[:n], np.float32), np.asarray(s.scalars[:n], np.float32))
    return float(np.abs(ours.posterior - rust[:n]).max()) if n else 0.0


def evaluate(s: dataset.SyllableSet, models: list[str], *, split: str = "heldout", bar: float = BAR) -> EvalReport:
    if split == "calib":
        raise EvalError("calib trained the templates and the model: evaluate on heldout (or dev, or gate)")
    if split not in dataset.SPLITS:
        raise EvalError(f"unknown split {split!r}")
    in_split = s.split == split
    synthetic = s.synthetic.astype(bool)
    rows = s.select(np.flatnonzero(in_split & ~synthetic))
    synth_rows = s.select(np.flatnonzero(in_split & synthetic))
    if not len(rows):
        raise EvalError(f"the export has no real rows in split {split!r}")
    tones = s.meta.tones
    labels = np.asarray(rows.label)
    template_ok = np.asarray(rows.template) == labels
    template = _scored(template_ok, labels, rows.speaker, tones)
    scores = []
    first_ok: np.ndarray | None = None
    for where in models:
        blob, manifest = load_model(where)
        if tuple(manifest["tones"]) != tones:
            raise EvalError(f"{where}: the model's tones {manifest['tones']} are not the export's {list(tones)}")
        fs = SETS[manifest["features"]]
        try:  # each model reads its own slice of the same rows (R150)
            model_rows, model_synth = rows.narrow(fs), synth_rows.narrow(fs)
        except dataset.ExportError as e:
            raise EvalError(f"{where}: {e}") from None
        post = rust_posteriors(blob, model_rows)
        pred = post.argmax(axis=1)
        ok = pred == labels
        sc = _scored(ok, labels, rows.speaker, tones)
        confusion = np.zeros((len(tones), len(tones)), int)
        np.add.at(confusion, (labels, pred), 1)
        per_speaker = sorted(set(rows.speaker.tolist()))
        better = sum(ok[rows.speaker == sp].mean() > template_ok[rows.speaker == sp].mean() for sp in per_speaker)
        synth_acc = None
        if len(synth_rows):
            synth_acc = float((rust_posteriors(blob, model_synth).argmax(axis=1) == model_synth.label).mean())
        delta = sc.accuracy - template.accuracy
        vs_first = None
        if first_ok is None:
            first_ok = ok
        else:
            d = float(ok.mean() - first_ok.mean())
            vs_first = (d, *_bootstrap(ok, first_ok, rows.speaker))
        scores.append(
            ModelScore(
                accuracy=sc.accuracy, per_tone=sc.per_tone, speakers=sc.speakers, name=str(where),
                data_mix=manifest["data_mix"], synthetic_train_rows=manifest["train"]["synthetic_rows"],
                train_rows=manifest["train"]["rows"], delta=delta,
                delta_ci=_bootstrap(ok, template_ok, rows.speaker), speakers_better=int(better),
                confusion=confusion.tolist(), parity_max_diff=_parity(blob, manifest, model_rows, post),
                synthetic_accuracy=synth_acc, clears=clears(delta, bar), verdict=_verdict(delta, bar),
                features=fs.id, vs_first=vs_first,
            )  # fmt: skip
        )
    return EvalReport(split, len(rows), len(synth_rows), bar, s.meta, template, scores)


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.3f}"


def report(r: EvalReport) -> str:
    tones = r.export.tones
    lines = [
        "# Neural tone model against the fitted templates",
        "",
        f"- split: {r.split} ({r.rows} real syllables; {r.synthetic_rows} synthetic scored apart)",
        f"- templates: {r.export.pack} (sha256 {r.export.pack_sha256[:12]}), argmax; not heard counts as wrong",
        f"- export: {r.export.selection}, register from {r.export.register_from}, tonalkit-py {r.export.tonalkit_py}; "
        f"{r.export.skipped_empty} syllables with no span are in neither count",
        f"- bar: model accuracy at least {100 * r.bar:.0f} points over the templates (R139, AISHELL-3 half)",
    ]
    if r.split == "dev":
        lines.append("- note: dev chose the epoch each model kept, so these numbers flatter the model; use heldout")
    lines += [
        "",
        "| Model | Features | Data mix | Train rows (synthetic) | Accuracy | Δ vs templates | Δ 95% (speakers) |"
        " Speakers better | Per speaker min / median / max | Synthetic rows | Rust vs numpy |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        f"| templates | n/a | n/a | n/a | {r.template.accuracy:.3f} | n/a | n/a | n/a | "
        f"{r.template.speakers[1]:.3f} / {r.template.speakers[2]:.3f} / {r.template.speakers[3]:.3f} | n/a | n/a |",
    ]
    for m in r.models:
        lines.append(
            f"| {Path(m.name).name} | {m.features} | {m.data_mix} | {m.train_rows} ({m.synthetic_train_rows}) | {m.accuracy:.3f} | "
            f"{100 * m.delta:+.1f} | {100 * m.delta_ci[0]:+.1f} to {100 * m.delta_ci[1]:+.1f} | "
            f"{m.speakers_better}/{m.speakers[0]} | {m.speakers[1]:.3f} / {m.speakers[2]:.3f} / {m.speakers[3]:.3f} | "
            f"{_pct(m.synthetic_accuracy)} | {m.parity_max_diff:.1e} |"
        )
    others = [m for m in r.models if m.vs_first is not None]
    if others:
        first = Path(r.models[0].name).name
        lines += ["", f"## Against {first} (same rows; Δ 95% over speaker resamples)", "",
                  "| Model | Features | Δ accuracy | Δ 95% |", "|---|---|---|---|"]  # fmt: skip
        for m in others:
            d, lo, hi = m.vs_first
            lines.append(f"| {Path(m.name).name} | {m.features} | {100 * d:+.1f} | {100 * lo:+.1f} to {100 * hi:+.1f} |")
    lines += ["", "## Per tone", "", "| Tone | templates | " + " | ".join(Path(m.name).name for m in r.models) + " |",
              "|---|---|" + "---|" * len(r.models)]  # fmt: skip
    for t in tones:
        lines.append(f"| {t} | {_pct(r.template.per_tone[t])} | " + " | ".join(_pct(m.per_tone[t]) for m in r.models) + " |")
    for m in r.models:
        lines += ["", f"## Confusion: {Path(m.name).name} (rows said, columns heard)", "",
                  "| said \\ heard | " + " | ".join(tones) + " |", "|---|" + "---|" * len(tones)]  # fmt: skip
        lines += [f"| {t} | " + " | ".join(str(v) for v in row) + " |" for t, row in zip(tones, m.confusion, strict=True)]
    lines += ["", "## Verdict", ""]
    lines += [f"- {Path(m.name).name}: {m.verdict}" for m in r.models]
    lines += [
        "",
        "Not checked here: the volunteer gate (minimal pairs, wrong-accept rate) with the neural evidence fused; "
        "that needs the model wired into fusion, after it clears this bar.",
    ]
    return "\n".join(lines) + "\n"


def _run(args: argparse.Namespace) -> int:
    try:
        s = dataset.load(Path(args.export), mmap=True)
        r = evaluate(s, args.model, split=args.split, bar=args.bar)
        write_text_atomic(Path(args.report), report(r))
    except (EvalError, dataset.ExportError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{r.split}: {r.rows} syllables; templates {r.template.accuracy:.3f}")
    for m in r.models:
        print(f"  {Path(m.name).name} ({m.data_mix}): {m.accuracy:.3f}, {m.verdict}")
    print(f"report written to {args.report}")
    return 0


def _bar(text: str) -> float:
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0.0 <= v < 1.0:
        raise argparse.ArgumentTypeError(f"must be in [0, 1), got {text}")
    return v


def register(actions) -> None:
    p = actions.add_parser("eval", help="trained weights against the fitted templates on held-out syllables (R141)")
    p.add_argument("export", metavar="EXPORT", help="the directory tkh nn export wrote")
    p.add_argument("--model", action="append", required=True, metavar="DIR",
                   help="a directory tkh nn train wrote; repeat to compare runs side by side")  # fmt: skip
    p.add_argument("--split", default="heldout", choices=("heldout", "dev", "gate"), help="default heldout")
    p.add_argument("--bar", type=_bar, default=BAR, help=f"accuracy over the templates to clear (default {BAR})")
    p.add_argument("--report", required=True, help="markdown report to write (keep it under the data root: it names speakers' splits)")
    p.set_defaults(func=_run)
