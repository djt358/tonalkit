"""`tkh nn eval` (R141): trained weights, run by the Rust forward pass that ships, against the
fitted templates on the same held-out syllables; one row per model so real-only, synthetic-only
and mixed runs read side by side; a verdict against the 5-point bar."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace

import numpy as np
import pytest
from nn_support import concat, syllables

from tonekit_harness import cli
from tonekit_harness.nn import dataset, evaluate, net, train
from tonekit_harness.nn import features as F

SMALL = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))
FAST = train.TrainOptions(epochs=12, batch=32, lr=1e-2, seed=0, shape=SMALL)


@pytest.fixture(scope="module")
def data() -> dataset.SyllableSet:
    return concat(
        syllables(400, seed=1, split="calib"),
        syllables(100, seed=2, split="dev"),
        syllables(300, seed=3, split="heldout", template_accuracy=0.6, speakers=5),
        syllables(60, seed=4, split="heldout", synthetic=True, source="synthetic-world"),
        syllables(100, seed=5, split="calib", synthetic=True, source="synthetic-world"),
    )


@pytest.fixture(scope="module")
def models(tmp_path_factory, data) -> dict[str, str]:
    where = tmp_path_factory.mktemp("models")
    out = {}
    for name, opts in {
        "real": FAST,
        "mixed": replace(FAST, mix="mixed", allow_synthetic=True),
        "untrained": replace(FAST, epochs=1, lr=1e-9),
    }.items():
        train.write(where / name, train.train(data, opts), data.meta, opts)
        out[name] = str(where / name)
    return out


def test_the_model_and_templates_are_scored_on_the_same_rows(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="heldout")
    m = r.models[0]
    rows = data.select((data.split == "heldout") & ~data.synthetic)
    assert r.rows == len(rows) == 300
    assert r.template.accuracy == pytest.approx(float((rows.template == rows.label).mean()))
    assert m.accuracy > 0.9
    assert m.delta == pytest.approx(m.accuracy - r.template.accuracy)
    assert m.data_mix == "real"


def test_not_heard_counts_against_the_templates(data, models):
    rows = data.select(np.flatnonzero((data.split == "heldout") & ~data.synthetic))
    deaf = replace(rows, template=np.full(len(rows), dataset.NOT_HEARD, np.int16))
    r = evaluate.evaluate(deaf, [models["real"]], split="heldout")
    assert r.template.accuracy == 0.0


def test_the_bar_decides_the_verdict(data, models):
    r = evaluate.evaluate(data, [models["real"], models["untrained"]], split="heldout", bar=0.05)
    real, untrained = r.models
    assert real.clears and "clears" in real.verdict
    assert "gate" in real.verdict, "the AISHELL bar alone does not wire it into fusion"
    assert not untrained.clears and "does not clear" in untrained.verdict
    high = evaluate.evaluate(data, [models["real"]], split="heldout", bar=0.99)
    assert not high.models[0].clears


def test_the_bar_is_compared_exactly():
    assert evaluate.clears(0.05, 0.05) and not evaluate.clears(0.0499999, 0.05)


def test_rust_and_numpy_agree_on_the_weights(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="heldout")
    assert r.models[0].parity_max_diff <= evaluate.PARITY_TOLERANCE


def test_models_read_side_by_side_with_their_data_mix(data, models):
    r = evaluate.evaluate(data, [models["real"], models["mixed"]], split="heldout")
    assert [m.data_mix for m in r.models] == ["real", "mixed"]
    assert r.models[1].synthetic_train_rows == 100
    assert r.models[0].synthetic_train_rows == 0
    text = evaluate.report(r)
    assert "| real |" in text and "| mixed |" in text


def test_synthetic_rows_of_the_split_are_reported_apart(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="heldout")
    assert r.synthetic_rows == 60
    assert r.models[0].synthetic_accuracy is not None
    assert r.rows == 300, "the headline is real rows only"


def test_per_tone_and_per_speaker_numbers(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="heldout")
    m = r.models[0]
    assert set(m.per_tone) == set(data.meta.tones)
    assert set(r.template.per_tone) == set(data.meta.tones)
    n, lo, mid, hi = m.speakers
    assert n == 5 and lo <= mid <= hi
    assert 0 <= m.speakers_better <= 5
    assert np.asarray(m.confusion).sum() == r.rows
    assert np.asarray(m.confusion).shape == (5, 5)


def test_the_speaker_bootstrap_is_deterministic_and_brackets_the_delta(data, models):
    a = evaluate.evaluate(data, [models["real"]], split="heldout").models[0]
    b = evaluate.evaluate(data, [models["real"]], split="heldout").models[0]
    assert a.delta_ci == b.delta_ci
    lo, hi = a.delta_ci
    assert lo <= a.delta <= hi


def test_calib_is_never_an_evaluation_split(data, models):
    with pytest.raises(evaluate.EvalError, match="calib"):
        evaluate.evaluate(data, [models["real"]], split="calib")


def test_dev_is_allowed_but_labelled(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="dev")
    assert "chose the epoch" in evaluate.report(r)


def test_an_empty_split_is_an_error(data, models):
    with pytest.raises(evaluate.EvalError, match="gate"):
        evaluate.evaluate(data, [models["real"]], split="gate")


def test_a_model_for_other_tones_is_refused(tmp_path, data, models):
    other = replace(data, meta=replace(data.meta, tones=("1", "2", "3", "4", "6")))
    with pytest.raises(evaluate.EvalError, match="tones"):
        evaluate.evaluate(other, [models["real"]], split="heldout")


def test_a_model_without_a_manifest_is_refused(tmp_path, data):
    (tmp_path / "m").mkdir()
    with pytest.raises(evaluate.EvalError, match="manifest"):
        evaluate.evaluate(data, [str(tmp_path / "m")], split="heldout")


def test_tampered_weights_are_refused(tmp_path, data, models):
    import shutil

    shutil.copytree(models["real"], tmp_path / "m")
    w = tmp_path / "m" / train.WEIGHTS
    blob = bytearray(w.read_bytes())
    blob[-1] ^= 0x01
    w.write_bytes(bytes(blob))
    with pytest.raises(evaluate.EvalError, match="weights_sha256"):
        evaluate.evaluate(data, [str(tmp_path / "m")], split="heldout")


def test_the_report_states_the_numbers_and_what_is_not_checked(data, models):
    r = evaluate.evaluate(data, [models["real"]], split="heldout")
    text = evaluate.report(r)
    assert text.startswith("# Neural tone model against the fitted templates")
    assert f"{r.template.accuracy:.3f}" in text
    assert f"{r.models[0].accuracy:.3f}" in text
    assert "Verdict" in text
    assert "volunteer gate" in text


def test_the_cli_writes_a_report(tmp_path, data, models, capsys):
    dataset.save(data, tmp_path / "export")
    out = tmp_path / "report.md"
    code = cli.main(["nn", "eval", str(tmp_path / "export"), "--model", models["real"], "--model", models["mixed"],
                     "--report", str(out)])  # fmt: skip
    assert code == 0
    assert out.read_text(encoding="utf-8").startswith("# Neural tone model")
    printed = capsys.readouterr().out
    assert "templates" in printed and "real" in printed


def test_the_cli_reports_errors(tmp_path, capsys):
    code = cli.main(["nn", "eval", str(tmp_path / "none"), "--model", str(tmp_path), "--report", str(tmp_path / "r.md")])
    assert code == 1
    assert "no export" in capsys.readouterr().err


# ---- feature sets (R150) ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def wide() -> dataset.SyllableSet:
    return concat(
        syllables(300, seed=1, features=F.FULL),
        syllables(80, seed=2, split="dev", features=F.FULL),
        syllables(200, seed=3, split="heldout", template_accuracy=0.6, speakers=5, features=F.FULL),
    )


@pytest.fixture(scope="module")
def arms(tmp_path_factory, wide) -> dict[str, str]:
    where = tmp_path_factory.mktemp("arms")
    out = {}
    for fs in F.SETS.values():
        opts = replace(FAST, shape=replace(SMALL, features=fs.id), features=fs.name)
        train.write(where / fs.name, train.train(wide, opts), wide.meta, opts)
        out[fs.name] = str(where / fs.name)
    return out


def test_each_arm_reads_its_own_slice_of_the_same_rows(wide, arms):
    names = ["v1", "spectral", "context2", "full"]
    r = evaluate.evaluate(wide, [arms[n] for n in names])
    assert r.rows == 200
    assert [m.features for m in r.models] == [F.feature_set(n).id for n in names]
    assert all(m.parity_max_diff < 1e-4 for m in r.models)
    assert all(m.accuracy > 0.8 for m in r.models)


def test_each_model_is_compared_with_the_first_on_the_same_rows(wide, arms):
    r = evaluate.evaluate(wide, [arms["v1"], arms["spectral"], arms["v1"]])
    first, spec, again = r.models
    assert first.vs_first is None
    d, lo, hi = spec.vs_first
    assert d == pytest.approx(spec.accuracy - first.accuracy)
    assert lo <= d <= hi
    assert again.vs_first == (0.0, 0.0, 0.0)
    text = evaluate.report(r)
    assert "## Against v1" in text and "| spectral | tone-features-v2-spectral |" in text
    assert "| v1 | tone-features-v1 | real |" in text


def test_a_model_on_a_set_the_export_lacks_is_refused(data, arms):
    with pytest.raises(evaluate.EvalError, match="wider --features"):
        evaluate.evaluate(data, [arms["full"]])


def test_a_manifest_on_an_unknown_set_is_refused(tmp_path, arms):
    shutil.copytree(arms["v1"], tmp_path / "m")
    m = json.loads((tmp_path / "m" / train.MANIFEST).read_text())
    m["features"] = "tone-features-v9"
    (tmp_path / "m" / train.MANIFEST).write_text(json.dumps(m))
    with pytest.raises(evaluate.EvalError, match="known feature set"):
        evaluate.load_model(tmp_path / "m")
