"""The numpy `tone-cnn-v1` trainer's network (R141): the forward pass matches the Rust one that
ships, the gradients match finite differences, and the weights file loads in Rust."""

from __future__ import annotations

import json

import numpy as np
import pytest
import tonalkit_py

from tonekit_harness.nn import net, safetensors
from tonekit_harness.nn import features as F
from tonekit_harness.nn.features import CHANNELS, FRAMES, SCALARS, TARGET_MASK

SMALL = net.Shape(convs=((6, 5, 1), (8, 3, 2)), hidden=12, tones=("1", "2", "3"), targets=3)


def batch(n: int, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, (n, CHANNELS, FRAMES)).astype(np.float32)
    x[:, 4, :] = TARGET_MASK
    s = rng.normal(0, 1, (n, SCALARS)).astype(np.float32)
    return x, s


def as_inputs(x: np.ndarray, s: np.ndarray) -> str:
    return json.dumps(
        [{"features": xi.reshape(-1).tolist(), "target": TARGET_MASK.astype(bool).tolist(), "scalars": si.tolist()}
         for xi, si in zip(x, s, strict=True)]  # fmt: skip
    )


def test_the_default_shape_is_the_recommended_model():
    shape = net.Shape.default(("1", "2", "3", "4", "5"))
    assert shape.convs == ((32, 5, 1), (48, 5, 2), (64, 3, 2))
    assert shape.hidden == 64 and shape.targets == 3
    params = net.init(shape, seed=0)
    n = sum(p.size for p in params.values())
    assert 20_000 < n < 100_000  # the research doc's ~25K sketch, under the 100K budget


def test_init_is_deterministic_and_seeded():
    a, b, c = net.init(SMALL, 7), net.init(SMALL, 7), net.init(SMALL, 8)
    assert a.keys() == b.keys()
    assert all(np.array_equal(a[k], b[k]) for k in a)
    assert any(not np.array_equal(a[k], c[k]) for k in a)
    assert all(v.dtype == np.float32 for v in a.values())


def test_tensor_names_and_layouts_are_pytorchs():
    p = net.init(SMALL, 0)
    assert p["conv.0.weight"].shape == (6, CHANNELS, 5)
    assert p["conv.1.weight"].shape == (8, 6, 3)
    assert p["fc.weight"].shape == (12, 8 + SCALARS)
    assert p["tone.weight"].shape == (3, 12) and p["target.weight"].shape == (3, 12)
    assert set(p) == {"conv.0.weight", "conv.0.bias", "conv.1.weight", "conv.1.bias", "fc.weight", "fc.bias",
                      "tone.weight", "tone.bias", "target.weight", "target.bias"}  # fmt: skip


@pytest.mark.parametrize("length", [96, 95, 7, 1])
@pytest.mark.parametrize(("k", "stride"), [(1, 1), (3, 1), (5, 2), (3, 3)])
def test_conv_matches_a_direct_loop(length, k, stride):
    rng = np.random.default_rng(length * 10 + k + stride)
    x = rng.normal(0, 1, (2, 3, length)).astype(np.float32)
    w = rng.normal(0, 1, (4, 3, k)).astype(np.float32)
    b = rng.normal(0, 1, 4).astype(np.float32)
    y, _ = net.conv_forward(x, w, b, stride)
    out_len = -(-length // stride)
    want = np.zeros((2, 4, out_len))
    for i in range(out_len):
        for j in range(k):
            t = i * stride + j - k // 2
            if 0 <= t < length:
                want[:, :, i] += np.einsum("bc,oc->bo", x[:, :, t], w[:, :, j])
    want += b[None, :, None]
    np.testing.assert_allclose(y, want, rtol=1e-5, atol=1e-5)


def test_forward_matches_the_rust_forward_pass():
    p = net.init(SMALL, 3)
    x, s = batch(16)
    ours = net.predict(SMALL, p, x, s)
    blob = safetensors.encode(p, net.metadata(SMALL, lect="cmn"))
    rust = json.loads(tonalkit_py.nn_forward(blob, as_inputs(x, s)))
    np.testing.assert_allclose(ours.posterior, [r["posterior"] for r in rust], atol=1e-5)
    np.testing.assert_allclose(ours.pitch_targets, [r["pitch_targets"] for r in rust], atol=1e-5)


def test_the_default_shape_also_matches_rust():
    shape = net.Shape.default(("1", "2", "3", "4", "5"))
    p = net.init(shape, 1)
    x, s = batch(8, seed=2)
    blob = safetensors.encode(p, net.metadata(shape, lect="cmn"))
    rust = json.loads(tonalkit_py.nn_forward(blob, as_inputs(x, s)))
    np.testing.assert_allclose(net.predict(shape, p, x, s).posterior, [r["posterior"] for r in rust], atol=1e-5)


def test_posteriors_sum_to_one_and_are_finite():
    p = net.init(SMALL, 0)
    x, s = batch(5)
    post = net.predict(SMALL, p, x, s).posterior
    assert post.shape == (5, 3)
    np.testing.assert_allclose(post.sum(axis=1), 1.0, atol=1e-6)
    assert np.isfinite(post).all()


@pytest.mark.parametrize("class_weights", [None, np.array([0.5, 2.0, 1.0])])
def test_gradients_match_finite_differences(class_weights):
    shape = net.Shape(convs=((3, 3, 1), (4, 3, 2)), hidden=5, tones=("1", "2", "3"), targets=3)
    p64 = {k: v.astype(np.float64) for k, v in net.init(shape, 11).items()}
    # Non-zero biases: with zero biases a position whose inputs are all zero sits exactly on the
    # ReLU's kink, where a central difference is not the gradient.
    bias_rng = np.random.default_rng(2)
    for k in p64:
        if k.endswith("bias"):
            p64[k] = bias_rng.normal(0, 0.1, p64[k].shape)
    x, s = batch(4, seed=5)
    x, s = x.astype(np.float64), s.astype(np.float64)
    labels = np.array([0, 1, 2, 1])
    targets = np.random.default_rng(1).normal(0, 1, (4, 3))
    has_targets = np.array([True, False, True, True])
    loss, grads = net.loss_and_grads(shape, p64, x, s, labels, targets, has_targets, target_weight=0.3, class_weights=class_weights)
    rng = np.random.default_rng(0)
    eps = 1e-6
    for name, value in p64.items():
        for _ in range(4):
            idx = tuple(rng.integers(0, d) for d in value.shape)
            old = value[idx]
            value[idx] = old + eps
            up, _ = net.loss_and_grads(shape, p64, x, s, labels, targets, has_targets, target_weight=0.3, class_weights=class_weights)
            value[idx] = old - eps
            down, _ = net.loss_and_grads(shape, p64, x, s, labels, targets, has_targets, target_weight=0.3, class_weights=class_weights)
            value[idx] = old
            numeric = (up - down) / (2 * eps)
            assert grads[name][idx] == pytest.approx(numeric, rel=1e-4, abs=1e-7), f"{name}{idx}"
    assert np.isfinite(loss)


def test_rows_without_pitch_targets_add_no_regression_loss():
    p = net.init(SMALL, 0)
    x, s = batch(3)
    labels = np.array([0, 1, 2])
    t = np.zeros((3, 3), np.float32)
    none = np.zeros(3, bool)
    base, _ = net.loss_and_grads(SMALL, p, x, s, labels, t, none, target_weight=1.0)
    huge, g = net.loss_and_grads(SMALL, p, x, s, labels, t + 1e6, none, target_weight=1.0)
    assert base == pytest.approx(huge)
    assert not g["target.weight"].any() and not g["target.bias"].any()


def test_metadata_names_the_architecture_features_and_tones():
    meta = net.metadata(SMALL, lect="cmn", extra={"tonalkit.data_mix": "real"})
    assert meta["tonalkit.arch"] == "tone-cnn-v1"
    assert meta["tonalkit.features"] == "tone-features-v1"
    assert meta["tonalkit.strides"] == "1,2"
    assert meta["tonalkit.tones"] == "1,2,3"
    assert meta["tonalkit.in_channels"] == "5" and meta["tonalkit.frames"] == "96" and meta["tonalkit.scalars"] == "10"
    assert meta["tonalkit.data_mix"] == "real"
    with pytest.raises(ValueError, match="reserved"):
        net.metadata(SMALL, lect="cmn", extra={"tonalkit.arch": "other"})


def test_the_weights_file_round_trips():
    p = net.init(SMALL, 0)
    meta = net.metadata(SMALL, lect="cmn")
    blob = safetensors.encode(p, meta)
    tensors, got_meta = safetensors.decode(blob)
    assert got_meta == meta
    assert tensors.keys() == p.keys()
    assert all(np.array_equal(tensors[k], p[k]) for k in p)
    assert safetensors.encode(p, meta) == blob, "byte-identical for the same weights"


def test_the_weights_file_refuses_non_finite_values():
    p = net.init(SMALL, 0)
    p["fc.bias"][0] = np.nan
    with pytest.raises(ValueError, match="fc.bias"):
        safetensors.encode(p, net.metadata(SMALL, lect="cmn"))


def test_rust_refuses_a_file_whose_sizes_disagree():
    p = net.init(SMALL, 0)
    meta = net.metadata(SMALL, lect="cmn") | {"tonalkit.scalars": "9"}
    with pytest.raises(ValueError, match="fc.weight"):
        tonalkit_py.nn_forward(safetensors.encode(p, meta), "[]")


# ---- feature sets (R150) ------------------------------------------------------------------------


@pytest.mark.parametrize("fs", [F.SPECTRAL, F.CONTEXT2, F.FULL], ids=lambda s: s.id)
def test_a_wide_input_model_matches_rust_and_declares_its_set(fs):
    shape = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"), features=fs.id)
    p = net.init(shape, 5)
    assert p["conv.0.weight"].shape == (8, fs.channels, 5)
    meta = net.metadata(shape, lect="cmn")
    assert meta["tonalkit.features"] == fs.id
    assert (meta["tonalkit.in_channels"], meta["tonalkit.frames"]) == (str(fs.channels), str(fs.frames))
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, (6, fs.channels, fs.frames)).astype(np.float32)
    x[:, F.TARGET, :] = fs.target_mask
    s = rng.normal(0, 1, (6, SCALARS)).astype(np.float32)
    inputs = json.dumps(
        [{"features": xi.reshape(-1).tolist(), "target": fs.target_mask.astype(bool).tolist(), "scalars": si.tolist()}
         for xi, si in zip(x, s, strict=True)]  # fmt: skip
    )
    rust = json.loads(tonalkit_py.nn_forward(safetensors.encode(p, meta), inputs))
    np.testing.assert_allclose(net.predict(shape, p, x, s).posterior, [r["posterior"] for r in rust], atol=1e-5)


def test_the_default_shape_takes_a_feature_set_and_refuses_an_unknown_one():
    assert net.Shape.default(("1", "2")).features == F.FEATURES
    assert net.Shape.default(("1", "2"), features=F.FULL.id).feature_set == F.FULL
    with pytest.raises(ValueError, match="unknown feature set"):
        net.Shape.default(("1", "2"), features="tone-features-v9")
