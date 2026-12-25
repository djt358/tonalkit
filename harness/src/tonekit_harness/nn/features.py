"""The sizes of the feature sets `tonalkit_nn::features` defines: `tone-features-v1` (R141) and the
wider sets (R148), and how to narrow a wide export to any of them. The features themselves are
only ever computed in Rust (`tonalkit_py.nn_inputs`).

Every set is v1 plus something, so v1's input is a slice of every other set's: an export made with
the widest set (`full`) trains every arm of an ablation on the same rows."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

FEATURES = "tone-features-v1"
SPAN_FRAMES = 32
FRAMES = 3 * SPAN_FRAMES
CHANNELS = 5
SCALARS = 10
PITCH, VOICING, DELTA, ENERGY, TARGET = range(CHANNELS)
SONORITY, LOW_BAND = CHANNELS, CHANNELS + 1  # a spectral set's extra channels
CHAO_MID = 3.0  # the pitch channel is Chao less this


@dataclass(frozen=True)
class FeatureSet:
    id: str
    name: str  # the short name the CLIs take
    context: int  # blocks of context each side of the target
    spectral: bool  # the sonority and low-band channels follow v1's five

    @property
    def channels(self) -> int:
        return CHANNELS + 2 if self.spectral else CHANNELS

    @property
    def frames(self) -> int:
        return (2 * self.context + 1) * SPAN_FRAMES

    @property
    def target_mask(self) -> np.ndarray:
        """1 on the target block's frames (the middle one), else 0: the target channel."""
        mask = np.zeros(self.frames, np.float32)
        mask[self.context * SPAN_FRAMES : (self.context + 1) * SPAN_FRAMES] = 1.0
        mask.flags.writeable = False
        return mask

    def contains(self, other: FeatureSet) -> bool:
        """Whether `other`'s input is a slice of this set's."""
        return other.context <= self.context and (self.spectral or not other.spectral)


V1 = FeatureSet(FEATURES, "v1", 1, False)
SPECTRAL = FeatureSet("tone-features-v2-spectral", "spectral", 1, True)
CONTEXT2 = FeatureSet("tone-features-v2-context2", "context2", 2, False)
FULL = FeatureSet("tone-features-v2-context2-spectral", "full", 2, True)
SETS = {s.id: s for s in (V1, SPECTRAL, CONTEXT2, FULL)}
TARGET_MASK = V1.target_mask


def feature_set(name: str) -> FeatureSet:
    """The set with this short name or id. Raises `ValueError` naming the choices otherwise."""
    for s in SETS.values():
        if name in (s.name, s.id):
            return s
    names = ", ".join(s.name for s in SETS.values())
    raise ValueError(f"unknown feature set {name!r} (choose one of {names}, or its tone-features id)")


def narrow(features: np.ndarray, have: FeatureSet, want: FeatureSet) -> np.ndarray:
    """`n × have.channels × have.frames` rows as `want`'s input: its channels, and its blocks
    around the target. A view where it can be; `features` itself when the sets are the same."""
    if features.shape[1:] != (have.channels, have.frames):
        raise ValueError(f"rows of shape {features.shape[1:]} are not {have.id}")
    if not have.contains(want):
        raise ValueError(f"{have.id} does not contain {want.id}")
    if want == have:
        return features
    skip = (have.context - want.context) * SPAN_FRAMES
    return features[:, : want.channels, skip : skip + want.frames]


def pitch_targets(features: np.ndarray, s: FeatureSet = V1) -> tuple[np.ndarray, np.ndarray]:
    """What the pitch-target head is trained to say: the target syllable's measured pitch on the
    Chao scale at its onset, middle and offset (the first, middle and last voiced frame of the
    target block), and whether there is one (at least three voiced frames). `features` is
    `n × channels × frames` in set `s`; returns `n × 3` (zeros where there is none) and `n` booleans."""
    block = slice(s.context * SPAN_FRAMES, (s.context + 1) * SPAN_FRAMES)
    pitch = features[:, PITCH, block]
    voiced = features[:, VOICING, block] > 0
    n = len(features)
    out = np.zeros((n, 3), np.float32)
    has = voiced.sum(axis=1) >= 3
    for row in np.flatnonzero(has):
        idx = np.flatnonzero(voiced[row])
        picks = idx[[0, len(idx) // 2, -1]]
        out[row] = pitch[row, picks] + CHAO_MID
    return out, has
