"""`tkh nn train EXPORT --out DIR`: train `tone-cnn-v1` on an export's calib speakers (R141).

- Training rows are the `calib` split's, as for every fit (R72): a heldout or gate row is never
  read, and dev rows only choose the epoch kept (the one with the best dev accuracy, the earlier
  on a tie; the last if there are no dev rows). Dev is always real rows only.
- `--mix real` (the default) trains on real recordings. `--mix synthetic` and `--mix mixed` add the
  export's synthetic rows, and need `--allow-synthetic` (R139: synthetic data for weights only
  behind an explicit opt-in).
- Deterministic: one seed draws the initial weights and every epoch's order, so the same export
  and options give the same weights, byte for byte.
- Writes `tone-cnn-v1.safetensors` (the sizes the Rust loader checks, the feature set, and the
  data mix in its metadata) and `manifest.json` (the exact mix of training and dev rows, the
  options, each epoch's loss and dev accuracy, the export it read)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import dataset, net, safetensors
from .features import SETS, feature_set, pitch_targets

WEIGHTS = "tone-cnn-v1.safetensors"
MANIFEST = "manifest.json"
MODEL_SCHEMA = "tonalkit.nn-model.v1"
MIXES = ("real", "synthetic", "mixed")


class TrainError(ValueError):
    """A run that may not or cannot happen."""


@dataclass(frozen=True)
class TrainOptions:
    epochs: int = 20
    batch: int = 256
    lr: float = 2e-3
    seed: int = 0
    mix: str = "real"
    allow_synthetic: bool = False
    target_weight: float = 0.1  # the pitch-target head's share of the loss
    balance: bool = False  # weight classes by inverse frequency
    width: float = 1.0  # scales the default shape's channels (R147)
    features: str | None = None  # a feature set's short name or id; None: the export's (R150)
    shape: net.Shape | None = None  # None: net.Shape.default over the export's tones, at `width`

    def check(self) -> None:
        if self.epochs < 1:
            raise TrainError(f"epochs must be at least 1, got {self.epochs}")
        if self.batch < 1:
            raise TrainError(f"batch must be at least 1, got {self.batch}")
        if not self.lr > 0:
            raise TrainError(f"lr must be positive, got {self.lr}")
        if self.mix not in MIXES:
            raise TrainError(f"mix must be one of {', '.join(MIXES)}, got {self.mix!r}")
        if not self.target_weight >= 0:
            raise TrainError(f"target_weight must be 0 or more, got {self.target_weight}")
        if not (math.isfinite(self.width) and self.width > 0):
            raise TrainError(f"width must be a positive number, got {self.width}")
        if self.features is not None:
            try:
                feature_set(self.features)
            except ValueError as e:
                raise TrainError(str(e)) from None
        if self.mix != "real" and not self.allow_synthetic:
            raise TrainError(f"--mix {self.mix} trains on synthetic rows: pass --allow-synthetic to opt in (R139)")


@dataclass(frozen=True)
class Epoch:
    epoch: int
    train_loss: float
    dev_accuracy: float | None
    # on a fixed sample of the training rows (`train_sample`): next to dev accuracy it says whether
    # the model underfits (both low: capacity or features) or overfits (train well above dev), R147
    train_accuracy: float | None = None


@dataclass(frozen=True)
class TrainResult:
    shape: net.Shape
    params: net.Params
    best_epoch: int
    history: list[Epoch]
    train_mix: dict
    dev_mix: dict = field(default_factory=dict)


def rows_for(s: dataset.SyllableSet, opts: TrainOptions) -> tuple[dataset.SyllableSet, dataset.SyllableSet]:
    """The training rows (calib, of the mix asked for) and the dev rows (real only)."""
    opts.check()
    synthetic = s.synthetic.astype(bool)
    calib = s.split == "calib"
    if opts.mix == "real":
        keep = calib & ~synthetic
    elif opts.mix == "synthetic":
        keep = calib & synthetic
    else:
        keep = calib
    if not calib.any():
        raise TrainError("the export has no calib rows: nothing may be trained on (only calib speakers are, R72)")
    if opts.mix == "synthetic" and not keep.any():
        raise TrainError("--mix synthetic, but the export has no synthetic calib rows")
    if not keep.any():
        raise TrainError(f"--mix {opts.mix} leaves no calib rows to train on")
    return s.select(np.flatnonzero(keep)), s.select(np.flatnonzero((s.split == "dev") & ~synthetic))


def class_weights(labels: np.ndarray, tones: int) -> np.ndarray:
    """Inverse-frequency weights scaled so the weighted row count equals the row count; a class
    with no rows weighs nothing."""
    counts = np.bincount(labels, minlength=tones).astype(np.float64)
    w = np.where(counts > 0, len(labels) / (tones * np.maximum(counts, 1)), 0.0)
    present = (counts > 0).sum()
    return (w * tones / present).astype(np.float32)


TRAIN_SAMPLE = 20_000


def train_sample(n: int, cap: int = TRAIN_SAMPLE, seed: int = 0) -> np.ndarray:
    """At most `cap` of `n` training rows, drawn once per run (sorted), for train accuracy."""
    if n <= cap:
        return np.arange(n)
    return np.sort(np.random.default_rng(seed).choice(n, cap, replace=False))


def accuracy(shape: net.Shape, params: net.Params, s: dataset.SyllableSet) -> float:
    post = net.predict(shape, params, np.asarray(s.features, np.float32), np.asarray(s.scalars, np.float32)).posterior
    return float((post.argmax(axis=1) == s.label).mean())


def train(s: dataset.SyllableSet, opts: TrainOptions) -> TrainResult:
    opts.check()
    fs = s.meta.feature_set if opts.features is None else feature_set(opts.features)
    try:
        s = s.narrow(fs)  # one wide export trains every arm of an ablation (R150)
    except dataset.ExportError as e:
        raise TrainError(str(e)) from None
    train_rows, dev_rows = rows_for(s, opts)
    shape = opts.shape or net.Shape.default(s.meta.tones, width=opts.width, features=fs.id)
    if shape.tones != s.meta.tones:
        raise TrainError(f"the model's tones {shape.tones} are not the export's {s.meta.tones}")
    if shape.features != fs.id:
        raise TrainError(f"the model reads {shape.features}, but training rows are {fs.id}")
    rng = np.random.default_rng(opts.seed)
    params = net.init(shape, int(rng.integers(2**31)))
    x = np.asarray(train_rows.features, np.float32)
    sc = np.asarray(train_rows.scalars, np.float32)
    labels = np.asarray(train_rows.label, np.int64)
    targets, has_targets = pitch_targets(x, fs)
    weights = class_weights(labels, len(shape.tones)) if opts.balance else None
    adam = _Adam(params, opts.lr)
    sample = train_rows.select(train_sample(len(train_rows), seed=opts.seed))
    history: list[Epoch] = []
    best: tuple[float, int, net.Params] | None = None
    for epoch in range(1, opts.epochs + 1):
        order = rng.permutation(len(x))
        total = 0.0
        for start in range(0, len(x), opts.batch):
            idx = np.sort(order[start : start + opts.batch])
            loss, grads = net.loss_and_grads(
                shape, params, x[idx], sc[idx], labels[idx], targets[idx], has_targets[idx],
                target_weight=opts.target_weight, class_weights=weights,
            )  # fmt: skip
            adam.step(params, grads)
            total += loss * len(idx)
        dev = accuracy(shape, params, dev_rows) if len(dev_rows) else None
        fit = accuracy(shape, params, sample)
        history.append(
            Epoch(epoch, round(total / len(x), 6), None if dev is None else round(dev, 6), round(fit, 6))
        )
        if dev is not None and (best is None or dev > best[0]):
            best = (dev, epoch, {k: v.copy() for k, v in params.items()})
    best_epoch, kept = (opts.epochs, params) if best is None else (best[1], best[2])
    return TrainResult(shape, kept, best_epoch, history, dataset.mix(train_rows), dataset.mix(dev_rows))


class _Adam:
    def __init__(self, params: net.Params, lr: float, b1: float = 0.9, b2: float = 0.999, eps: float = 1e-8):
        self.lr, self.b1, self.b2, self.eps, self.t = lr, b1, b2, eps, 0
        self.m = {k: np.zeros_like(v) for k, v in params.items()}
        self.v = {k: np.zeros_like(v) for k, v in params.items()}

    def step(self, params: net.Params, grads: net.Params) -> None:
        self.t += 1
        c1, c2 = 1 - self.b1**self.t, 1 - self.b2**self.t
        for k, g in grads.items():
            self.m[k] = self.b1 * self.m[k] + (1 - self.b1) * g
            self.v[k] = self.b2 * self.v[k] + (1 - self.b2) * g * g
            update = self.lr * (self.m[k] / c1) / (np.sqrt(self.v[k] / c2) + self.eps)
            params[k] = (params[k] - update).astype(np.float32)


def write(out: Path, result: TrainResult, meta: dataset.ExportMeta, opts: TrainOptions) -> None:
    """The weights file and its manifest, written to `out` (replaced whole)."""
    synthetic = result.train_mix["synthetic_rows"] > 0
    extra = {
        "tonalkit.data_mix": opts.mix,
        "tonalkit.synthetic": "true" if synthetic else "false",
        "tonalkit.rows_sha256": result.train_mix["rows_sha256"],
        "tonalkit.export_pack_sha256": meta.pack_sha256,
    }
    blob = safetensors.encode(result.params, net.metadata(result.shape, lect=meta.lect, extra=extra))
    options = {k: v for k, v in asdict(opts).items() if k != "shape"}
    manifest = {
        "schema": MODEL_SCHEMA,
        "arch": net.ARCH,
        "features": result.shape.features,
        "tones": list(result.shape.tones),
        "lect": meta.lect,
        "shape": {"convs": [list(c) for c in result.shape.convs], "hidden": result.shape.hidden,
                  "targets": result.shape.targets},  # fmt: skip
        "parameters": int(sum(v.size for v in result.params.values())),
        "data_mix": opts.mix,
        "synthetic": synthetic,
        "train": result.train_mix,
        "dev": result.dev_mix,
        "options": options,
        "best_epoch": result.best_epoch,
        "history": [asdict(h) for h in result.history],
        "export": {**asdict(meta), "tones": list(meta.tones)},
        "weights_sha256": hashlib.sha256(blob).hexdigest(),
    }
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    (tmp / WEIGHTS).write_bytes(blob)
    (tmp / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)


def _run(args: argparse.Namespace) -> int:
    opts = TrainOptions(
        epochs=args.epochs, batch=args.batch, lr=args.lr, seed=args.seed, mix=args.mix,
        allow_synthetic=args.allow_synthetic, target_weight=args.target_weight, balance=args.balance,
        width=args.width, features=args.features,
    )  # fmt: skip
    try:
        opts.check()
        s = dataset.load(Path(args.export), mmap=True)
        result = train(s, opts)
        write(Path(args.out), result, s.meta, opts)
    except (TrainError, dataset.ExportError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    best = result.history[result.best_epoch - 1]
    dev = "n/a (no dev rows)" if best.dev_accuracy is None else f"{best.dev_accuracy:.3f}"
    print(
        f"trained {net.ARCH} on {result.shape.features} ({result.train_mix['rows']} {opts.mix} rows, {result.train_mix['speakers']} speakers); "
        f"kept epoch {result.best_epoch} of {opts.epochs}, dev accuracy {dev}, train accuracy {best.train_accuracy:.3f}\n"
        f"  {Path(args.out) / WEIGHTS}\n  then: uv run tkh nn eval {args.export} --model {args.out}"
    )
    return 0


def register(actions) -> None:
    p = actions.add_parser("train", help="train tone-cnn-v1 on an export's calib speakers (R141)")
    p.add_argument("export", metavar="EXPORT", help="the directory tkh nn export wrote")
    p.add_argument("--out", required=True, help="directory for the weights and manifest (replaced)")
    p.add_argument("--mix", choices=MIXES, default="real", help="training rows: real (default), synthetic or mixed")
    p.add_argument("--allow-synthetic", action="store_true", help="opt in to synthetic rows (needed by --mix synthetic/mixed)")
    p.add_argument("--epochs", type=int, default=TrainOptions.epochs, help=f"default {TrainOptions.epochs}")
    p.add_argument("--batch", type=int, default=TrainOptions.batch, help=f"default {TrainOptions.batch}")
    p.add_argument("--lr", type=float, default=TrainOptions.lr, help=f"Adam learning rate (default {TrainOptions.lr})")
    p.add_argument("--seed", type=int, default=0, help="initial weights and epoch order (default 0)")
    p.add_argument("--target-weight", type=float, default=TrainOptions.target_weight,
                   help=f"the pitch-target head's share of the loss (default {TrainOptions.target_weight})")  # fmt: skip
    p.add_argument("--balance", action="store_true", help="weight tones by inverse frequency")
    p.add_argument("--features", choices=[f.name for f in SETS.values()],
                   help="train on this feature set, a slice of the export's (R150; default: the export's)")  # fmt: skip
    p.add_argument("--width", type=float, default=1.0, help="scale every layer's channels (default 1; 2 is ~4x the weights)")
    p.set_defaults(func=_run)
