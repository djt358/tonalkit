"""The harness's view of the feature sets (R148): sizes, names and narrowing a wide export to any
arm of an ablation. The features themselves are computed in Rust; tests that call it are in
test_nn_export.py and crates/tonalkit-py/tests/test_nn.py."""

from __future__ import annotations

import numpy as np
import pytest

from tonekit_harness.nn import features as F


def test_the_four_sets_have_rusts_ids_and_sizes():
    sizes = {s.id: (s.channels, s.frames, s.context, s.spectral) for s in F.SETS.values()}
    assert sizes == {
        "tone-features-v1": (5, 96, 1, False),
        "tone-features-v2-spectral": (7, 96, 1, True),
        "tone-features-v2-context2": (5, 160, 2, False),
        "tone-features-v2-context2-spectral": (7, 160, 2, True),
    }
    assert F.V1.id == F.FEATURES and (F.V1.channels, F.V1.frames) == (F.CHANNELS, F.FRAMES)
    assert F.FULL.id == "tone-features-v2-context2-spectral"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("v1", "tone-features-v1"),
        ("spectral", "tone-features-v2-spectral"),
        ("context2", "tone-features-v2-context2"),
        ("full", "tone-features-v2-context2-spectral"),
        ("tone-features-v2-spectral", "tone-features-v2-spectral"),
    ],
)
def test_a_set_is_found_by_short_name_or_id(name, expected):
    assert F.feature_set(name).id == expected


@pytest.mark.parametrize("name", ["", "v2", "tone-features-v3", "FULL", "context"])
def test_an_unknown_set_is_an_error_naming_the_choices(name):
    with pytest.raises(ValueError, match="v1, spectral, context2, full"):
        F.feature_set(name)


@pytest.mark.parametrize("s", list(F.SETS.values()), ids=lambda s: s.id)
def test_each_sets_target_mask_is_its_middle_block(s):
    mask = s.target_mask
    assert mask.shape == (s.frames,) and not mask.flags.writeable
    assert np.flatnonzero(mask).tolist() == list(range(s.context * 32, s.context * 32 + 32))


@pytest.mark.parametrize(
    ("wide", "narrow", "ok"),
    [
        (F.FULL, F.V1, True),
        (F.FULL, F.SPECTRAL, True),
        (F.FULL, F.CONTEXT2, True),
        (F.FULL, F.FULL, True),
        (F.SPECTRAL, F.V1, True),
        (F.CONTEXT2, F.V1, True),
        (F.V1, F.V1, True),
        (F.V1, F.SPECTRAL, False),
        (F.V1, F.CONTEXT2, False),
        (F.SPECTRAL, F.CONTEXT2, False),
        (F.CONTEXT2, F.SPECTRAL, False),
        (F.SPECTRAL, F.FULL, False),
    ],
)
def test_a_set_contains_another_only_when_it_has_its_context_and_channels(wide, narrow, ok):
    assert wide.contains(narrow) is ok


def wide_rows(n: int = 4) -> np.ndarray:
    rng = np.random.default_rng(0)
    x = rng.normal(size=(n, F.FULL.channels, F.FULL.frames)).astype(np.float32)
    x[:, F.TARGET, :] = F.FULL.target_mask
    return x


def test_narrowing_keeps_the_channels_and_the_frames_around_the_target():
    x = wide_rows()
    v1 = F.narrow(x, F.FULL, F.V1)
    assert v1.shape == (4, 5, 96)
    assert np.array_equal(v1, x[:, :5, 32:128])
    assert np.array_equal(v1[:, F.TARGET, :], np.broadcast_to(F.V1.target_mask, (4, 96)))
    spec = F.narrow(x, F.FULL, F.SPECTRAL)
    assert np.array_equal(spec, x[:, :, 32:128])
    ctx = F.narrow(x, F.FULL, F.CONTEXT2)
    assert np.array_equal(ctx, x[:, :5, :])
    assert F.narrow(x, F.FULL, F.FULL) is x


def test_narrowing_to_a_set_the_rows_lack_is_an_error():
    x = wide_rows()[:, :5, 32:128]
    with pytest.raises(ValueError, match="tone-features-v1 does not contain tone-features-v2-spectral"):
        F.narrow(x, F.V1, F.SPECTRAL)
    with pytest.raises(ValueError, match="shape"):
        F.narrow(x, F.FULL, F.V1)


@pytest.mark.parametrize("s", list(F.SETS.values()), ids=lambda s: s.id)
def test_pitch_targets_read_each_sets_target_block(s):
    x = np.zeros((2, s.channels, s.frames), np.float32)
    lo = s.context * 32
    x[0, F.PITCH, lo : lo + 32] = np.linspace(-1, 1, 32)
    x[0, F.VOICING, lo : lo + 32] = 1.0
    x[1, F.PITCH, :lo] = 2.0  # voiced only outside the target: no targets
    x[1, F.VOICING, :lo] = 1.0
    out, has = F.pitch_targets(x, s)
    assert has.tolist() == [True, False]
    assert out[0] == pytest.approx([2.0, 3.0 + np.linspace(-1, 1, 32)[16], 4.0])
    assert out[1].tolist() == [0.0, 0.0, 0.0]


def test_pitch_targets_default_to_v1():
    x = np.zeros((1, 5, 96), np.float32)
    x[0, F.PITCH, 32:64] = 1.0
    x[0, F.VOICING, 32:64] = 1.0
    assert F.pitch_targets(x)[0][0].tolist() == [4.0, 4.0, 4.0]
