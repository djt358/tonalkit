"""Neural evidence for grading (R142): a trained `tone-cnn-v1` turned into `Evidence::Neural`
entries for an assessment's `external` list, one list per syllable of the intended reading.

Each syllable's entry is the model's probability of the tone the reading intends there, from the
same features training read (`tonalkit_py.nn_inputs` on the intended reading's decoded spans) and
the Rust forward pass (`tonalkit_py.nn_forward`). A syllable with an empty span gets none. Fusion
adds `β_nn · logit(p)` to its logit (spec §7.4); `with_beta_neural` sets β_nn in a calibration.
This is the harness's gate check only: the library does not load or run the model."""

from __future__ import annotations

import hashlib
import json
import math
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import tonalkit_py

from ..manifest import Candidate, to_candidate_json
from .features import SETS
from .evaluate import EvalError, load_model
from .train import WEIGHTS


def entries(inputs: Sequence[dict | None], probs: Sequence[float], tones: Sequence[str], intended: Sequence[str],
            tag: str) -> list[list[dict]]:  # fmt: skip
    """The `external` lists: `probs` holds p(intended tone) for each non-empty input, in order."""
    out, it = [], iter(probs)
    for x, tone in zip(inputs, intended, strict=True):
        if x is None:
            out.append([])
            continue
        p = next(it)
        out.append([{"Neural": {"p_correct": p, "model": tag}}] if tone in tones else [])
    return out


def with_beta_neural(calib_json: str | None, beta: float) -> str:
    """`calib_json` with its fusion weight β_nn replaced by `beta`."""
    if calib_json is None:
        raise ValueError("--beta-neural needs a calibration file (--calib, or one beside the pack)")
    if not math.isfinite(beta):
        raise ValueError(f"--beta-neural must be a finite number, got {beta}")
    calib = json.loads(calib_json)
    calib["fusion"]["beta_neural"] = beta
    return json.dumps(calib)


@dataclass(frozen=True)
class NeuralEvidence:
    where: Path
    blob: bytes
    tones: tuple[str, ...]
    lect: str
    tag: str  # Evidence::Neural's `model`: arch and the weights' sha256 prefix
    features: str = "tone-features-v1"  # the feature set the model reads (R148)

    @staticmethod
    def load(where: str | Path) -> NeuralEvidence:
        try:
            blob, manifest = load_model(where)
        except EvalError as e:
            raise ValueError(str(e)) from e
        sha = hashlib.sha256(blob).hexdigest()
        return NeuralEvidence(Path(where), blob, tuple(manifest["tones"]), manifest["lect"],
                              f"{manifest['arch']}:{sha[:12]}", manifest["features"])  # fmt: skip

    def check_pack(self, pack_toml: str) -> None:
        pack = tomllib.loads(pack_toml)
        tones = tuple(str(t["id"]) for t in pack.get("tone", []))
        lect = pack["pack"]["lect"]
        if tones != self.tones or lect != self.lect:
            raise ValueError(
                f"{self.where}: the model is for {self.lect} tones {list(self.tones)}, the pack is {lect} tones {list(tones)}"
            )

    def evidence(self, analysis_json: str, pack_toml: str, calib_json: str | None, grading: dict,
                 intended: Candidate) -> list[list[dict]]:  # fmt: skip
        decoded = json.loads(
            tonalkit_py.decode(analysis_json, pack_toml, calib_json, json.dumps(grading), f"[{to_candidate_json(intended)}]")
        )
        spans = [s["span"] for s in decoded["candidates"][0]["syllables"]]
        if SETS[self.features].spectral and not json.loads(analysis_json).get("low_band"):
            raise ValueError(f"{self.where}: the model reads the low-band track, which this analysis lacks (an older build's cache?)")
        inputs = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans), self.features))
        present = [(x, t) for x, t in zip(inputs, intended.tones, strict=True) if x is not None]
        probs = []
        if present:
            out = json.loads(tonalkit_py.nn_forward(self.blob, json.dumps([x for x, _ in present])))
            probs = [o["posterior"][self.tones.index(t)] if t in self.tones else 0.0 for o, (_, t) in zip(out, present, strict=True)]
        return entries(inputs, probs, self.tones, intended.tones, self.tag)


__all__ = ["WEIGHTS", "NeuralEvidence", "entries", "with_beta_neural"]
