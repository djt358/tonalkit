"""Synthetic syllable sets for the neural pipeline's tests: numbers shaped like the export, with a
tone that a small model can learn from the pitch channel. No audio, no recording of anyone."""

from __future__ import annotations

import numpy as np

from tonekit_harness.nn import dataset
from tonekit_harness.nn.features import PITCH, SCALARS, SPAN_FRAMES, TARGET, V1, VOICING, FeatureSet

TONES = ("1", "2", "3", "4", "5")
# Chao contours (less 3) per tone over the target block: level high, rise, dip, fall, mid.
SHAPES = {
    0: lambda t: 2.0 + 0 * t,
    1: lambda t: -0.5 + 2.5 * t,
    2: lambda t: -1.0 - 1.5 * np.sin(np.pi * t),
    3: lambda t: 2.0 - 3.5 * t,
    4: lambda t: 0.0 * t,
}


def meta(**over) -> dataset.ExportMeta:
    fields = dict(
        tones=TONES, lect="cmn", pack="packs/cmn/cmn.toml", pack_sha256="a" * 64, calib_sha256=None,
        tonalkit_py="test", register_from="speaker", selection="--select synthetic-test", clips=0, skipped_empty=0,
    )  # fmt: skip
    fields.update(over)
    return dataset.ExportMeta(**fields)


def syllables(
    n: int,
    *,
    seed: int = 0,
    split: str | list[str] = "calib",
    noise: float = 0.3,
    template_accuracy: float = 0.7,
    synthetic: bool = False,
    source: str = "aishell3",
    speakers: int = 6,
    features: FeatureSet = V1,
) -> dataset.SyllableSet:
    """`n` rows; labels cycle through the tones; the templates heard the right tone on about
    `template_accuracy` of them."""
    rng = np.random.default_rng(seed)
    labels = (np.arange(n) % len(TONES)).astype(np.int16)
    fs = features
    features = np.zeros((n, fs.channels, fs.frames), np.float32)
    t = np.linspace(0, 1, SPAN_FRAMES)
    lo = fs.context * SPAN_FRAMES
    for i, y in enumerate(labels):
        features[i, PITCH, :] = rng.normal(0, noise, fs.frames)
        features[i, PITCH, lo : lo + SPAN_FRAMES] += SHAPES[int(y)](t)
        features[i, VOICING, :] = 0.9
        if fs.spectral:
            features[i, fs.channels - 2 :, :] = rng.uniform(0, 1, (2, fs.frames))
    features[:, TARGET, :] = fs.target_mask
    right = rng.random(n) < template_accuracy
    wrong = (labels + 1 + rng.integers(0, len(TONES) - 1, n)) % len(TONES)
    template = np.where(right, labels, wrong).astype(np.int16)
    splits = np.array([split] * n if isinstance(split, str) else [split[i % len(split)] for i in range(n)])
    speaker = np.array([f"c/{splits[i]}-{i % speakers}" for i in range(n)])
    return dataset.SyllableSet(
        meta=meta(clips=n, features=fs.id),
        features=features,
        scalars=rng.normal(0, 0.1, (n, SCALARS)).astype(np.float32),
        label=labels,
        template=template,
        speaker=speaker,
        split=splits,
        clip=np.array([f"c/{seed}-{i}" for i in range(n)]),
        syllable=np.zeros(n, np.int16),
        source=np.array([source] * n),
        synthetic=np.full(n, synthetic),
        transform=np.array(["tone-swap" if synthetic else ""] * n),
    )


def concat(*sets: dataset.SyllableSet) -> dataset.SyllableSet:
    cols = {c: np.concatenate([getattr(s, c) for s in sets]) for c in dataset.COLUMNS}
    return dataset.SyllableSet(meta=sets[0].meta, **cols)
