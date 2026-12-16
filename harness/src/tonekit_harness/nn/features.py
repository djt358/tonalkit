"""The sizes of feature set `tone-features-v1`, as `tonalkit_nn::features` defines them (R141).
The features themselves are only ever computed in Rust (`tonalkit_py.nn_inputs`)."""

from __future__ import annotations

import numpy as np

FEATURES = "tone-features-v1"
SPAN_FRAMES = 32
FRAMES = 3 * SPAN_FRAMES
CHANNELS = 5
SCALARS = 10
PITCH, VOICING, DELTA, ENERGY, TARGET = range(CHANNELS)
TARGET_MASK = np.zeros(FRAMES, np.float32)
TARGET_MASK[SPAN_FRAMES : 2 * SPAN_FRAMES] = 1.0
TARGET_MASK.flags.writeable = False
CHAO_MID = 3.0  # the pitch channel is Chao less this


def pitch_targets(features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What the pitch-target head is trained to say: the target syllable's measured pitch on the
    Chao scale at its onset, middle and offset (the first, middle and last voiced frame of the
    target block), and whether there is one (at least three voiced frames). `features` is
    `n × CHANNELS × FRAMES`; returns `n × 3` (zeros where there is none) and `n` booleans."""
    block = slice(SPAN_FRAMES, 2 * SPAN_FRAMES)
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
