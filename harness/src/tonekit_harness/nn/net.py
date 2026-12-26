"""`tone-cnn-v1` in numpy, with its gradients: the trainer's half of the model whose forward pass
ships in `tonalkit-nn` (R139, R141).

Convolutions ("same" padding, `k // 2` each side, output `i` centred on input `i · stride`), ReLU,
a mean over the target syllable's pooled positions, the per-syllable scalars, a hidden layer
(ReLU), then a softmax tone head and a pitch-target head. Tensor names and layouts are PyTorch's,
as the Rust loader reads them. No framework: the model is small enough that numpy trains it on a
laptop CPU, and nothing new enters the harness's dependencies."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from .features import FEATURES, SCALARS, SETS, TARGET, FeatureSet

ARCH = "tone-cnn-v1"
Params = dict[str, np.ndarray]


@dataclass(frozen=True)
class Shape:
    convs: tuple[tuple[int, int, int], ...]  # (out channels, kernel width, stride) per layer
    hidden: int
    tones: tuple[str, ...]  # the posterior's order: the pack's tone ids
    targets: int = 3  # onset, mid and offset on the Chao scale
    features: str = FEATURES  # the input's feature set (R150)

    def __post_init__(self) -> None:
        if self.features not in SETS:
            raise ValueError(f"unknown feature set {self.features!r}")

    @property
    def feature_set(self) -> FeatureSet:
        return SETS[self.features]

    @staticmethod
    def default(tones: tuple[str, ...], width: float = 1.0, features: str = FEATURES) -> Shape:
        """The research doc's recommended model (convs 32/48/64, hidden 64), with every layer's
        channels scaled by `width` (rounded, at least 1); kernels and strides stay (R147). The
        input is feature set `features` (R150)."""

        def w(n: int) -> int:
            return max(1, round(n * width))

        convs = ((w(32), 5, 1), (w(48), 5, 2), (w(64), 3, 2))
        return Shape(convs=convs, hidden=w(64), tones=tuple(tones), features=features)

    @property
    def stride(self) -> int:
        out = 1
        for _, _, s in self.convs:
            out *= s
        return out


@dataclass(frozen=True)
class Prediction:
    posterior: np.ndarray  # n × tones
    pitch_targets: np.ndarray  # n × targets


def init(shape: Shape, seed: int) -> Params:
    """He-normal weights and zero biases, float32, from one seeded generator (same seed, same bits)."""
    rng = np.random.default_rng(seed)

    def he(out: int, fan_in: int, *rest: int) -> np.ndarray:
        return (rng.standard_normal((out, *rest)) * np.sqrt(2.0 / fan_in)).astype(np.float32)

    p: Params = {}
    cin = shape.feature_set.channels
    for i, (cout, k, _) in enumerate(shape.convs):
        if k % 2 == 0:
            raise ValueError(f"conv {i}: kernel width {k} must be odd")
        p[f"conv.{i}.weight"] = he(cout, cin * k, cin, k)
        p[f"conv.{i}.bias"] = np.zeros(cout, np.float32)
        cin = cout
    p["fc.weight"] = he(shape.hidden, cin + SCALARS, cin + SCALARS)
    p["fc.bias"] = np.zeros(shape.hidden, np.float32)
    p["tone.weight"] = he(len(shape.tones), shape.hidden, shape.hidden) * np.float32(0.1)
    p["tone.bias"] = np.zeros(len(shape.tones), np.float32)
    p["target.weight"] = he(shape.targets, shape.hidden, shape.hidden) * np.float32(0.1)
    p["target.bias"] = np.zeros(shape.targets, np.float32)
    return p


def metadata(shape: Shape, *, lect: str, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The weights file's `__metadata__`: the sizes the Rust loader checks, the feature set, and
    `extra` (provenance). `extra` may not override a reserved key."""
    meta = {
        "tonalkit.arch": ARCH,
        "tonalkit.features": shape.features,
        "tonalkit.in_channels": str(shape.feature_set.channels),
        "tonalkit.frames": str(shape.feature_set.frames),
        "tonalkit.scalars": str(SCALARS),
        "tonalkit.strides": ",".join(str(s) for _, _, s in shape.convs),
        "tonalkit.tones": ",".join(shape.tones),
        "tonalkit.lect": lect,
    }
    for key, value in (extra or {}).items():
        if key in meta:
            raise ValueError(f"metadata key {key!r} is reserved")
        meta[key] = value
    return meta


# ---- layers -------------------------------------------------------------------------------------


def conv_forward(x: np.ndarray, w: np.ndarray, b: np.ndarray, stride: int):
    """`x` is batch × cin × len; returns batch × cout × ceil(len / stride) and the backward cache."""
    n, cin, length = x.shape
    cout, _, k = w.shape
    half = k // 2
    out_len = -(-length // stride)
    padded = np.zeros((n, cin, max((out_len - 1) * stride + k, half + length)), x.dtype)
    padded[:, :, half : half + length] = x
    idx = (np.arange(out_len) * stride)[:, None] + np.arange(k)[None, :]
    cols = padded[:, :, idx].transpose(0, 2, 1, 3).reshape(n, out_len, cin * k)
    y = cols @ w.reshape(cout, cin * k).T + b
    return y.transpose(0, 2, 1), (cols, x.shape, padded.shape)


def conv_backward(dy: np.ndarray, w: np.ndarray, cache, stride: int):
    cols, (n, cin, length), padded_shape = cache
    cout, _, k = w.shape
    out_len = dy.shape[2]
    dy2 = dy.transpose(0, 2, 1)  # n × out_len × cout
    dw = (dy2.reshape(-1, cout).T @ cols.reshape(-1, cin * k)).reshape(cout, cin, k)
    db = dy2.sum(axis=(0, 1))
    dcols = (dy2 @ w.reshape(cout, cin * k)).reshape(n, out_len, cin, k).transpose(0, 2, 1, 3)
    dpadded = np.zeros(padded_shape, dy.dtype)
    for j in range(k):
        dpadded[:, :, j : j + (out_len - 1) * stride + 1 : stride] += dcols[:, :, :, j]
    half = k // 2
    return dpadded[:, :, half : half + length], dw, db


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def _forward(shape: Shape, p: Params, x: np.ndarray, s: np.ndarray):
    h, caches = x, []
    for i, (_, _, stride) in enumerate(shape.convs):
        z, cache = conv_forward(h, p[f"conv.{i}.weight"], p[f"conv.{i}.bias"], stride)
        caches.append((cache, z > 0))
        h = np.maximum(z, 0)
    # Pooled position i is centred on frame i · stride; the target channel says which are the target's.
    keep = (x[:, TARGET, :: shape.stride][:, : h.shape[2]] > 0.5).astype(x.dtype)
    count = keep.sum(axis=1, keepdims=True)
    if (count == 0).any():
        raise ValueError("an input's target mask selects no pooled position")
    pooled = (h * keep[:, None, :]).sum(axis=2) / count
    u = np.concatenate([pooled, s], axis=1)
    zf = u @ p["fc.weight"].T + p["fc.bias"]
    hf = np.maximum(zf, 0)
    logits = hf @ p["tone.weight"].T + p["tone.bias"]
    targets = hf @ p["target.weight"].T + p["target.bias"]
    return logits, targets, (caches, h, keep, count, u, zf, hf)


def predict(shape: Shape, p: Params, x: np.ndarray, s: np.ndarray, batch: int = 4096) -> Prediction:
    """The posterior and pitch targets of each row, in batches."""
    posts, targets = [], []
    for start in range(0, len(x), batch):
        logits, t, _ = _forward(shape, p, x[start : start + batch], s[start : start + batch])
        posts.append(_softmax(logits))
        targets.append(t)
    if not posts:
        return Prediction(np.zeros((0, len(shape.tones)), np.float32), np.zeros((0, shape.targets), np.float32))
    return Prediction(np.concatenate(posts), np.concatenate(targets))


def loss_and_grads(
    shape: Shape,
    p: Params,
    x: np.ndarray,
    s: np.ndarray,
    labels: np.ndarray,
    targets: np.ndarray,
    has_targets: np.ndarray,
    *,
    target_weight: float,
    class_weights: np.ndarray | None = None,
) -> tuple[float, Params]:
    """Mean cross-entropy (each row weighted by its class's weight, if given) plus `target_weight`
    times the pitch-target head's mean squared error over the rows that have targets (counted
    over all rows), and the gradient of that loss for every parameter."""
    n = len(x)
    logits, pred_t, (caches, h, keep, count, u, zf, hf) = _forward(shape, p, x, s)
    post = _softmax(logits)
    rows = np.arange(n)
    w = np.ones(n, x.dtype) if class_weights is None else class_weights[labels].astype(x.dtype)
    total = w.sum()
    ce = -(w * np.log(np.maximum(post[rows, labels], 1e-30))).sum() / total
    mask = has_targets.astype(x.dtype)[:, None]
    diff = (pred_t - targets) * mask
    mse = (diff**2).sum() / (n * shape.targets)
    loss = float(ce + target_weight * mse)

    g: Params = {}
    dlogits = post.copy()
    dlogits[rows, labels] -= 1
    dlogits *= (w / total)[:, None]
    dt = target_weight * 2 * diff / (n * shape.targets)
    g["tone.weight"] = dlogits.T @ hf
    g["tone.bias"] = dlogits.sum(axis=0)
    g["target.weight"] = dt.T @ hf
    g["target.bias"] = dt.sum(axis=0)
    dhf = dlogits @ p["tone.weight"] + dt @ p["target.weight"]
    dzf = dhf * (zf > 0)
    g["fc.weight"] = dzf.T @ u
    g["fc.bias"] = dzf.sum(axis=0)
    du = dzf @ p["fc.weight"]
    dpooled = du[:, : h.shape[1]]
    dh = dpooled[:, :, None] * (keep / count)[:, None, :]
    for i in reversed(range(len(shape.convs))):
        cache, positive = caches[i]
        dz = dh * positive
        dh, g[f"conv.{i}.weight"], g[f"conv.{i}.bias"] = conv_backward(
            dz, p[f"conv.{i}.weight"], cache, shape.convs[i][2]
        )
    return loss, {k: v.astype(p[k].dtype) for k, v in g.items()}
