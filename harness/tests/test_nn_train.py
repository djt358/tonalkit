"""`tkh nn train` (R141): a deterministic numpy run on the calib speakers' rows, model selection
on dev, never a heldout or gate row, synthetic rows only behind an explicit opt-in, and a
manifest that records the exact data mix."""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest
import tonalkit_py
from nn_support import concat, syllables

from tonekit_harness import cli
from tonekit_harness.nn import dataset, net, safetensors, train

SMALL = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))
FAST = train.TrainOptions(epochs=12, batch=32, lr=1e-2, seed=0, shape=SMALL)


@pytest.fixture(scope="module")
def data() -> dataset.SyllableSet:
    return concat(syllables(400, seed=1, split="calib"), syllables(100, seed=2, split="dev"))


@pytest.fixture(scope="module")
def trained(data) -> train.TrainResult:
    return train.train(data, FAST)


def weights(result: train.TrainResult) -> bytes:
    return safetensors.encode(result.params, net.metadata(result.shape, lect="cmn"))


def test_a_run_learns_a_learnable_tone(trained):
    assert trained.history[-1].dev_accuracy > 0.9
    assert trained.history[0].train_loss > trained.history[-1].train_loss
    assert [h.epoch for h in trained.history] == list(range(1, 13))


def test_the_kept_weights_are_the_best_dev_epoch(trained):
    best = max(trained.history, key=lambda h: (h.dev_accuracy, -h.epoch))
    assert trained.best_epoch == best.epoch


def test_a_run_is_deterministic(data, trained):
    again = train.train(data, FAST)
    assert weights(again) == weights(trained)
    assert again.history == trained.history
    other = train.train(data, replace(FAST, seed=1))
    assert weights(other) != weights(trained)


def test_heldout_and_gate_rows_are_never_read(data, trained):
    """Rows of heldout and gate speakers, even with every label wrong, change nothing."""
    poison = concat(syllables(200, seed=3, split="heldout"), syllables(50, seed=4, split="gate"))
    poison = poison.select(np.arange(len(poison)))
    flipped = replace(poison, label=((poison.label + 1) % 5).astype(np.int16))
    with_poison = train.train(concat(data, flipped), FAST)
    assert weights(with_poison) == weights(trained)
    assert with_poison.train_mix == trained.train_mix


def test_dev_rows_select_but_never_train(data, trained):
    assert trained.train_mix["rows"] == 400
    assert trained.dev_mix["rows"] == 100
    assert set(trained.train_mix) >= {"rows_sha256", "by_source", "by_transform"}


def test_no_dev_rows_keeps_the_last_epoch(data):
    calib_only = data.select(data.split == "calib")
    r = train.train(calib_only, FAST)
    assert r.best_epoch == FAST.epochs
    assert all(h.dev_accuracy is None for h in r.history)


def test_no_calib_rows_is_an_error(data):
    with pytest.raises(train.TrainError, match="no calib"):
        train.train(data.select(data.split == "dev"), FAST)


def test_synthetic_rows_need_the_opt_in(data):
    synth = syllables(200, seed=5, split="calib", synthetic=True, source="synthetic-world")
    both = concat(data, synth)
    for mix in ("synthetic", "mixed"):
        with pytest.raises(train.TrainError, match="--allow-synthetic"):
            train.train(both, replace(FAST, mix=mix))


def test_a_real_run_ignores_synthetic_rows(data, trained):
    synth = syllables(200, seed=5, split="calib", synthetic=True, source="synthetic-world")
    r = train.train(concat(data, synth), FAST)
    assert weights(r) == weights(trained)
    assert r.train_mix["synthetic_rows"] == 0


def test_mixed_and_synthetic_runs_read_what_they_say(data):
    synth = syllables(200, seed=5, split="calib", synthetic=True, source="synthetic-world")
    both = concat(data, synth)
    mixed = train.train(both, replace(FAST, mix="mixed", allow_synthetic=True, epochs=1))
    assert (mixed.train_mix["real_rows"], mixed.train_mix["synthetic_rows"]) == (400, 200)
    only = train.train(both, replace(FAST, mix="synthetic", allow_synthetic=True, epochs=1))
    assert (only.train_mix["real_rows"], only.train_mix["synthetic_rows"]) == (0, 200)
    assert only.train_mix["by_transform"] == {"tone-swap": 200}
    # Model selection is always on real dev rows, whatever trained.
    assert mixed.dev_mix["synthetic_rows"] == 0 and only.dev_mix["synthetic_rows"] == 0


def test_a_synthetic_run_with_no_synthetic_rows_is_an_error(data):
    with pytest.raises(train.TrainError, match="no synthetic"):
        train.train(data, replace(FAST, mix="synthetic", allow_synthetic=True))


def test_balance_weights_classes_by_inverse_frequency(data):
    skewed = data.select(np.flatnonzero((data.label != 4) | (np.arange(len(data)) % 3 == 0)))
    w = train.class_weights(skewed.select(skewed.split == "calib").label, 5)
    counts = np.bincount(skewed.select(skewed.split == "calib").label, minlength=5)
    assert w[4] > w[0]
    np.testing.assert_allclose((w * counts).sum(), counts.sum())
    assert train.class_weights(np.array([0, 0, 1], np.int16), 3)[2] == 0.0, "an absent class weighs nothing"


@pytest.mark.parametrize(
    ("field", "value", "needle"),
    [("epochs", 0, "epochs"), ("batch", 0, "batch"), ("lr", 0.0, "lr"), ("mix", "half", "mix"),
     ("target_weight", -1.0, "target_weight")],
)  # fmt: skip
def test_bad_options_are_refused(field, value, needle):
    with pytest.raises(train.TrainError, match=needle):
        replace(FAST, **{field: value}).check()


def test_written_model_loads_in_rust_and_records_its_data(tmp_path, data, trained):
    out = tmp_path / "model"
    train.write(out, trained, data.meta, FAST)
    blob = (out / train.WEIGHTS).read_bytes()
    _, meta = safetensors.decode(blob)
    assert meta["tonalkit.data_mix"] == "real"
    assert meta["tonalkit.synthetic"] == "false"
    assert meta["tonalkit.rows_sha256"] == trained.train_mix["rows_sha256"]
    assert meta["tonalkit.features"] == "tone-features-v1"
    x = data.features[:2]
    inputs = [{"features": r.reshape(-1).tolist(), "target": (r[4] > 0.5).tolist(), "scalars": s.tolist()}
              for r, s in zip(x, data.scalars[:2], strict=True)]  # fmt: skip
    rust = json.loads(tonalkit_py.nn_forward(blob, json.dumps(inputs)))
    ours = net.predict(trained.shape, trained.params, x, data.scalars[:2]).posterior
    np.testing.assert_allclose([r["posterior"] for r in rust], ours, atol=1e-5)

    manifest = json.loads((out / train.MANIFEST).read_text())
    assert manifest["schema"] == "tonalkit.nn-model.v1"
    assert manifest["arch"] == "tone-cnn-v1" and manifest["features"] == "tone-features-v1"
    assert manifest["data_mix"] == "real" and manifest["synthetic"] is False
    assert manifest["train"] == trained.train_mix and manifest["dev"] == trained.dev_mix
    assert manifest["best_epoch"] == trained.best_epoch
    assert manifest["weights_sha256"] == __import__("hashlib").sha256(blob).hexdigest()
    assert manifest["export"]["pack_sha256"] == data.meta.pack_sha256
    assert manifest["options"]["seed"] == 0 and manifest["options"]["mix"] == "real"
    assert manifest["parameters"] == sum(v.size for v in trained.params.values())
    assert len(manifest["history"]) == FAST.epochs


def test_the_cli_trains_from_an_export(tmp_path, data):
    dataset.save(data, tmp_path / "export")
    code = cli.main(["nn", "train", str(tmp_path / "export"), "--out", str(tmp_path / "m"), "--epochs", "1"])
    assert code == 0
    assert (tmp_path / "m" / train.WEIGHTS).is_file() and (tmp_path / "m" / train.MANIFEST).is_file()


def test_the_cli_refuses_synthetic_without_the_opt_in(tmp_path, data, capsys):
    dataset.save(data, tmp_path / "export")
    code = cli.main(["nn", "train", str(tmp_path / "export"), "--out", str(tmp_path / "m"), "--mix", "mixed"])
    assert code == 1
    assert "--allow-synthetic" in capsys.readouterr().err
    assert not (tmp_path / "m").exists()


# ---- width and train accuracy (R147) ------------------------------------------------------------


def test_width_scales_every_layer_of_the_default_shape():
    base = net.Shape.default(("1", "2", "3", "4", "5"))
    wide = net.Shape.default(("1", "2", "3", "4", "5"), width=2.0)
    assert [c[0] for c in wide.convs] == [2 * c[0] for c in base.convs]
    assert [c[1:] for c in wide.convs] == [c[1:] for c in base.convs], "kernels and strides stay"
    assert wide.hidden == 2 * base.hidden
    half = net.Shape.default(("1", "2"), width=0.5)
    assert [c[0] for c in half.convs] == [16, 24, 32] and half.hidden == 32
    assert net.Shape.default(("1", "2"), width=0.01).hidden >= 1


@pytest.mark.parametrize("width", [0.0, -1.0, float("nan")])
def test_a_width_that_is_not_positive_is_refused(width):
    with pytest.raises(train.TrainError, match="width"):
        train.TrainOptions(width=width).check()


def test_the_width_option_trains_a_wider_model(data):
    r = train.train(data, train.TrainOptions(epochs=1, width=0.5))
    assert r.shape.hidden == 32
    assert r.shape == net.Shape.default(data.meta.tones, width=0.5)


def test_each_epoch_records_its_training_accuracy(trained):
    assert all(h.train_accuracy is not None and 0.0 <= h.train_accuracy <= 1.0 for h in trained.history)
    assert trained.history[-1].train_accuracy > 0.9


def test_training_accuracy_reads_a_fixed_sample_of_at_most_the_cap(data):
    idx = train.train_sample(10, cap=4, seed=0)
    assert len(idx) == 4 and list(idx) == sorted(idx)
    assert list(train.train_sample(10, cap=4, seed=0)) == list(idx)
    assert list(train.train_sample(3, cap=4, seed=0)) == [0, 1, 2]


def test_the_manifest_records_width_and_train_accuracy(tmp_path, data):
    opts = train.TrainOptions(epochs=1, width=0.5)
    r = train.train(data, opts)
    train.write(tmp_path / "m", r, data.meta, opts)
    m = json.loads((tmp_path / "m" / train.MANIFEST).read_text())
    assert m["options"]["width"] == 0.5
    assert m["shape"]["hidden"] == 32
    assert "train_accuracy" in m["history"][0]


def test_the_cli_takes_width(tmp_path, data):
    dataset.save(data, tmp_path / "export")
    assert cli.main(["nn", "train", str(tmp_path / "export"), "--out", str(tmp_path / "m"), "--epochs", "1",
                     "--width", "0.5"]) == 0  # fmt: skip
    m = json.loads((tmp_path / "m" / train.MANIFEST).read_text())
    assert m["shape"]["hidden"] == 32
