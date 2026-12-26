"""`nn_inputs` and `nn_forward`: the neural model's features and forward pass, from Python (R141).

Training reads features through `nn_inputs` so that the numbers are the ones inference computes,
and evaluation runs the trained weights through `nn_forward`, the Rust forward pass that ships."""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest
import tonalkit_py

from support import RATE, candidate, standard_grading

CHANNELS, FRAMES, SCALARS = 5, 96, 10


@pytest.fixture(scope="module")
def analysis_json(pcm) -> str:
    return tonalkit_py.analyze(pcm, RATE)


@pytest.fixture(scope="module")
def spans(analysis_json, pack_toml, calib_json) -> list[dict]:
    """The intended reading's syllable spans, as `decode` reports them."""
    decoded = json.loads(
        tonalkit_py.decode(
            analysis_json,
            pack_toml,
            calib_json,
            json.dumps(standard_grading()),
            json.dumps([candidate("intended", ["4", "1", "3"])]),
        )
    )
    return [s["span"] for s in decoded["candidates"][0]["syllables"]]


def safetensors(tensors: dict[str, np.ndarray], metadata: dict[str, str]) -> bytes:
    """A minimal F32 safetensors file."""
    header: dict = {"__metadata__": metadata}
    offset, blobs = 0, []
    for name, array in tensors.items():
        blob = np.ascontiguousarray(array, dtype="<f4").tobytes()
        header[name] = {"dtype": "F32", "shape": list(array.shape), "data_offsets": [offset, offset + len(blob)]}
        offset += len(blob)
        blobs.append(blob)
    text = json.dumps(header).encode()
    text += b" " * (-len(text) % 8)
    return struct.pack("<Q", len(text)) + text + b"".join(blobs)


def model(seed: int = 0, channels: int = CHANNELS, frames: int = FRAMES, features: str = "tone-features-v1") -> bytes:
    """`tone-cnn-v1` at the recommended sizes (or the given input) with random weights."""
    rng = np.random.default_rng(seed)
    tensors, cin = {}, channels
    for i, (cout, k) in enumerate([(8, 5), (8, 3)]):
        tensors[f"conv.{i}.weight"] = rng.normal(0, 0.3, (cout, cin, k))
        tensors[f"conv.{i}.bias"] = rng.normal(0, 0.1, cout)
        cin = cout
    tensors["fc.weight"] = rng.normal(0, 0.3, (16, cin + SCALARS))
    tensors["fc.bias"] = rng.normal(0, 0.1, 16)
    tensors["tone.weight"] = rng.normal(0, 0.3, (5, 16))
    tensors["tone.bias"] = rng.normal(0, 0.1, 5)
    tensors["target.weight"] = rng.normal(0, 0.3, (3, 16))
    tensors["target.bias"] = rng.normal(0, 0.1, 3)
    metadata = {
        "tonalkit.arch": "tone-cnn-v1",
        "tonalkit.in_channels": str(channels),
        "tonalkit.frames": str(frames),
        "tonalkit.scalars": str(SCALARS),
        "tonalkit.strides": "1,2",
        "tonalkit.tones": "1,2,3,4,5",
        "tonalkit.lect": "cmn",
        "tonalkit.features": features,
    }
    return safetensors(tensors, metadata)


# ---- nn_inputs -----------------------------------------------------------------------------


def test_one_input_per_span_at_the_feature_sizes(analysis_json, spans):
    inputs = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans)))
    assert len(inputs) == len(spans) == 3
    for x in inputs:
        assert set(x) == {"features", "target", "scalars"}
        assert len(x["features"]) == CHANNELS * FRAMES
        assert x["target"] == [32 <= f < 64 for f in range(FRAMES)]
        assert len(x["scalars"]) == SCALARS
        assert all(np.isfinite(x["features"])) and all(np.isfinite(x["scalars"]))


def test_inputs_are_deterministic(analysis_json, spans):
    assert tonalkit_py.nn_inputs(analysis_json, json.dumps(spans)) == tonalkit_py.nn_inputs(
        analysis_json, json.dumps(spans)
    )


def test_an_empty_span_has_no_input(analysis_json, spans):
    empty = {"start_frame": 10, "end_frame": 10}
    inputs = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps([spans[0], empty, spans[2]])))
    assert inputs[1] is None
    assert inputs[0] is not None and inputs[2] is not None
    assert json.loads(tonalkit_py.nn_inputs(analysis_json, "[]")) == []


def test_the_grading_register_shapes_the_pitch(pcm, spans):
    """Features are read in the register the utterance is graded with: a given warm register
    places the same frames at other Chao values than the take's own cold-start one."""
    cold = json.loads(tonalkit_py.nn_inputs(tonalkit_py.analyze(pcm, RATE), json.dumps(spans)))
    register = {"floor_st": 5.0, "median_st": 12.0, "ceil_st": 30.0, "n_syllables": 40}
    warm_analysis = tonalkit_py.analyze(pcm, RATE, register_json=json.dumps(register))
    warm = json.loads(tonalkit_py.nn_inputs(warm_analysis, json.dumps(spans)))
    assert cold[1]["features"][:FRAMES] != warm[1]["features"][:FRAMES]


@pytest.mark.parametrize(
    ("analysis", "spans_json", "needle"),
    [
        ("{", "[]", "analysis_json"),
        (None, "{", "spans_json"),
        (None, '[{"start_frame": -1, "end_frame": 2}]', "spans_json"),
    ],
)
def test_bad_json_is_a_value_error(analysis_json, analysis, spans_json, needle):
    with pytest.raises(ValueError, match=needle):
        tonalkit_py.nn_inputs(analysis or analysis_json, spans_json)


# ---- feature sets (R150) ------------------------------------------------------------------

SETS = {
    "tone-features-v1": (5, 96, 1),
    "tone-features-v2-spectral": (7, 96, 1),
    "tone-features-v2-context2": (5, 160, 2),
    "tone-features-v2-context2-spectral": (7, 160, 2),
}


def test_the_analysis_carries_the_low_band_track(analysis_json):
    a = json.loads(analysis_json)
    assert len(a["low_band"]) == len(a["sonority"]) == len(a["energy"]["db"])
    assert all(0.0 <= v <= 1.0 for v in a["low_band"])


@pytest.mark.parametrize("features", sorted(SETS))
def test_every_feature_set_has_its_sizes_and_contains_v1(analysis_json, spans, features):
    channels, frames, context = SETS[features]
    v1 = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans)))
    wide = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans), features))
    for x, base in zip(wide, v1, strict=True):
        f = np.array(x["features"], np.float32).reshape(channels, frames)
        mid = context * 32
        assert x["target"] == [mid <= i < mid + 32 for i in range(frames)]
        skip = (context - 1) * 32
        assert f[:5, skip : skip + 96].ravel().tolist() == np.array(base["features"], np.float32).tolist()
        assert x["scalars"] == base["scalars"]


def test_the_default_feature_set_is_v1(analysis_json, spans):
    assert tonalkit_py.nn_inputs(analysis_json, json.dumps(spans)) == tonalkit_py.nn_inputs(
        analysis_json, json.dumps(spans), "tone-features-v1"
    )


@pytest.mark.parametrize("features", ["", "tone-features-v2", "v1", "tone-features-v3"])
def test_an_unknown_feature_set_is_a_value_error(analysis_json, spans, features):
    with pytest.raises(ValueError, match="feature set"):
        tonalkit_py.nn_inputs(analysis_json, json.dumps(spans), features)


def test_a_wide_model_runs_on_wide_inputs(analysis_json, spans):
    features = "tone-features-v2-context2-spectral"
    inputs = tonalkit_py.nn_inputs(analysis_json, json.dumps(spans), features)
    out = json.loads(tonalkit_py.nn_forward(model(3, 7, 160, features), inputs))
    assert len(out) == 3
    for o in out:
        assert abs(sum(o["posterior"]) - 1.0) < 1e-5
    with pytest.raises(ValueError, match="input 0"):
        tonalkit_py.nn_forward(model(3), inputs)


# ---- nn_forward ----------------------------------------------------------------------------


def test_forward_gives_a_posterior_and_pitch_targets_per_input(analysis_json, spans):
    inputs = [x for x in json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans))) if x]
    out = json.loads(tonalkit_py.nn_forward(model(), json.dumps(inputs)))
    assert len(out) == len(inputs)
    for o in out:
        assert set(o) == {"posterior", "pitch_targets"}
        assert len(o["posterior"]) == 5 and abs(sum(o["posterior"]) - 1.0) < 1e-5
        assert len(o["pitch_targets"]) == 3
    assert tonalkit_py.nn_forward(model(), json.dumps(inputs)) == tonalkit_py.nn_forward(
        model(), json.dumps(inputs)
    )
    assert out[0] != json.loads(tonalkit_py.nn_forward(model(seed=1), json.dumps(inputs)))[0]


def test_forward_of_nothing_is_nothing():
    assert json.loads(tonalkit_py.nn_forward(model(), "[]")) == []


def test_forward_accepts_a_bytearray(analysis_json, spans):
    inputs = [x for x in json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans))) if x]
    want = tonalkit_py.nn_forward(model(), json.dumps(inputs))
    assert tonalkit_py.nn_forward(bytearray(model()), json.dumps(inputs)) == want


def test_malformed_weights_are_a_value_error():
    with pytest.raises(ValueError, match="malformed"):
        tonalkit_py.nn_forward(b"not a weights file", "[]")


def test_a_wrong_sized_input_is_a_value_error(analysis_json, spans):
    x = json.loads(tonalkit_py.nn_inputs(analysis_json, json.dumps(spans)))[0]
    x["scalars"] = x["scalars"][:-1]
    with pytest.raises(ValueError, match="input 0: .*scalars"):
        tonalkit_py.nn_forward(model(), json.dumps([x]))


def test_bad_inputs_json_is_a_value_error():
    with pytest.raises(ValueError, match="inputs_json"):
        tonalkit_py.nn_forward(model(), "{")
