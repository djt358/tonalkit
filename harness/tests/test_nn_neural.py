"""Neural evidence in grading (R142): `tkh eval --neural MODEL --beta-neural B` passes the model's
probability of each intended tone to fusion as `Evidence::Neural`, through the assessment's
`external` list, so the volunteer gate can be graded with and without it. No engine change: the
model is not part of the library until the gate check passes. Synthetic audio only."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import tonalkit_py
from nn_support import concat, syllables
from support import gate_corpus, write_manifest

from tonekit_harness import cli, evaluate
from tonekit_harness.eval_results import load_results
from tonekit_harness.nn import features as F
from tonekit_harness.nn import net, neural, train
from tonekit_harness.repo import repo_root

PACK = repo_root() / "packs" / "cmn" / "cmn.toml"
CALIB = repo_root() / "packs" / "cmn" / "cmn.calib.json"
SMALL = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))


@pytest.fixture(scope="module")
def model(tmp_path_factory) -> str:
    where = tmp_path_factory.mktemp("model") / "m"
    data = concat(syllables(200, seed=1), syllables(50, seed=2, split="dev"))
    opts = train.TrainOptions(epochs=2, batch=32, lr=1e-2, shape=SMALL)
    train.write(where, train.train(data, opts), data.meta, opts)
    return str(where)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("gate")
    clips = gate_corpus(root)
    return write_manifest(root / "manifest.jsonl", clips), clips


def grade(manifest, tmp_path, *extra) -> dict:
    out = tmp_path / f"r{len(list(tmp_path.iterdir()))}.json"
    argv = ["eval", "--manifest", str(manifest), "--pack", str(PACK), "--calib", str(CALIB), "--allow-synthetic",
            "--report", str(out.with_suffix(".md")), "--results", str(out), *extra]  # fmt: skip
    assert cli.main(argv) == 0
    return {c.id: c for c in load_results(out).clips}


def test_evidence_is_the_models_probability_of_each_intended_tone(model, corpus):
    _, clips = corpus
    clip = clips[0]
    ev = neural.NeuralEvidence.load(model)
    _, pcm = evaluate.read_wav(corpus[0].parent / clip.path, clip.id)
    analysis = tonalkit_py.analyze(pcm, 16_000)
    grading = evaluate.grading_target("cmn-standard")
    external = ev.evidence(analysis, PACK.read_text(), CALIB.read_text(), grading, clip.intended)
    assert len(external) == len(clip.intended.tones)
    decoded = json.loads(tonalkit_py.decode(analysis, PACK.read_text(), CALIB.read_text(), json.dumps(grading),
                                            f"[{evaluate.to_candidate_json(clip.intended)}]"))  # fmt: skip
    spans = [s["span"] for s in decoded["candidates"][0]["syllables"]]
    inputs = json.loads(tonalkit_py.nn_inputs(analysis, json.dumps(spans)))
    blob = (ev.where / train.WEIGHTS).read_bytes()
    for entries, x, tone in zip(external, inputs, clip.intended.tones, strict=True):
        if x is None:
            assert entries == []
            continue
        post = json.loads(tonalkit_py.nn_forward(blob, json.dumps([x])))[0]["posterior"]
        assert entries == [{"Neural": {"p_correct": post[SMALL.tones.index(tone)], "model": ev.tag}}]
    assert ev.tag.startswith("tone-cnn-v1:") and len(ev.tag) == len("tone-cnn-v1:") + 12


def test_an_empty_span_gets_no_evidence():
    assert neural.entries([None, {"x": 1}], [0.25], ("1", "2"), ["2", "1"], "t") == [
        [],
        [{"Neural": {"p_correct": 0.25, "model": "t"}}],
    ]


def test_a_weight_of_zero_grades_exactly_as_without(model, corpus, tmp_path):
    manifest, _ = corpus
    plain = grade(manifest, tmp_path)
    zero = grade(manifest, tmp_path, "--neural", model, "--beta-neural", "0")
    assert {k: (c.overall, [s.p_correct for s in c.syllables]) for k, c in plain.items()} == {
        k: (c.overall, [s.p_correct for s in c.syllables]) for k, c in zero.items()
    }


def test_a_positive_weight_moves_each_syllable_by_the_models_logit(model, corpus, tmp_path):
    manifest, _ = corpus
    plain = grade(manifest, tmp_path)
    fused = grade(manifest, tmp_path, "--neural", model, "--beta-neural", "1")
    moved = [
        (a.p_correct, b.p_correct)
        for k in plain
        for a, b in zip(plain[k].syllables, fused[k].syllables, strict=True)
        if a.measured != "NotMeasured"
    ]
    assert moved and any(abs(a - b) > 1e-4 for a, b in moved)


def test_the_report_names_the_model_and_weight(model, corpus, tmp_path):
    manifest, _ = corpus
    grade(manifest, tmp_path, "--neural", model, "--beta-neural", "0.5")
    text = next(p for p in sorted(tmp_path.glob("*.md"))).read_text(encoding="utf-8")
    assert "neural evidence" in text and "tone-cnn-v1:" in text and "β_nn 0.5" in text


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        (["--neural", "MODEL"], "--beta-neural"),
        (["--beta-neural", "1"], "--neural"),
    ],
)
def test_neural_and_its_weight_come_together(model, corpus, tmp_path, capsys, extra, needle):
    manifest, _ = corpus
    extra = [model if e == "MODEL" else e for e in extra]
    code = cli.main(["eval", "--manifest", str(manifest), "--pack", str(PACK), "--allow-synthetic",
                     "--report", str(tmp_path / "r.md"), *extra])  # fmt: skip
    assert code == 1
    assert needle in capsys.readouterr().err


def test_the_weight_replaces_the_calibrations():
    calib = json.loads(CALIB.read_text())
    out = json.loads(neural.with_beta_neural(CALIB.read_text(), 0.75))
    assert out["fusion"]["beta_neural"] == 0.75
    calib["fusion"]["beta_neural"] = 0.75
    assert out == calib
    with pytest.raises(ValueError, match="calibration"):
        neural.with_beta_neural(None, 1.0)
    with pytest.raises(ValueError, match="finite"):
        neural.with_beta_neural(CALIB.read_text(), float("nan"))


def test_a_model_for_other_tones_is_refused(model):
    ev = neural.NeuralEvidence.load(model)
    with pytest.raises(ValueError, match="tones"):
        replace(ev, tones=("1", "2")).check_pack(PACK.read_text())
    ev.check_pack(PACK.read_text())


def test_a_directory_without_a_model_is_refused(tmp_path):
    with pytest.raises(ValueError, match="manifest"):
        neural.NeuralEvidence.load(str(tmp_path))



# ---- feature sets (R150) ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def wide_model(tmp_path_factory) -> str:
    where = tmp_path_factory.mktemp("wide") / "m"
    data = concat(syllables(200, seed=1, features=F.FULL), syllables(50, seed=2, split="dev", features=F.FULL))
    opts = train.TrainOptions(epochs=2, batch=32, lr=1e-2, shape=replace(SMALL, features=F.FULL.id))
    train.write(where, train.train(data, opts), data.meta, opts)
    return str(where)


def test_a_wide_model_gets_its_own_feature_set(wide_model, corpus):
    _, clips = corpus
    clip = clips[0]
    ev = neural.NeuralEvidence.load(wide_model)
    assert ev.features == F.FULL.id
    _, pcm = evaluate.read_wav(corpus[0].parent / clip.path, clip.id)
    analysis = tonalkit_py.analyze(pcm, 16_000)
    grading = evaluate.grading_target("cmn-standard")
    external = ev.evidence(analysis, PACK.read_text(), CALIB.read_text(), grading, clip.intended)
    decoded = json.loads(tonalkit_py.decode(analysis, PACK.read_text(), CALIB.read_text(), json.dumps(grading),
                                            f"[{evaluate.to_candidate_json(clip.intended)}]"))  # fmt: skip
    spans = [s["span"] for s in decoded["candidates"][0]["syllables"]]
    inputs = json.loads(tonalkit_py.nn_inputs(analysis, json.dumps(spans), F.FULL.id))
    blob = (ev.where / train.WEIGHTS).read_bytes()
    for entries, x, tone in zip(external, inputs, clip.intended.tones, strict=True):
        if x is None:
            assert entries == []
            continue
        post = json.loads(tonalkit_py.nn_forward(blob, json.dumps([x])))[0]["posterior"]
        assert entries == [{"Neural": {"p_correct": post[SMALL.tones.index(tone)], "model": ev.tag}}]


def test_a_spectral_model_refuses_an_analysis_without_the_low_band(wide_model, model, corpus):
    _, clips = corpus
    clip = clips[0]
    _, pcm = evaluate.read_wav(corpus[0].parent / clip.path, clip.id)
    a = json.loads(tonalkit_py.analyze(pcm, 16_000))
    a.pop("low_band")
    old = json.dumps(a)
    grading = evaluate.grading_target("cmn-standard")
    with pytest.raises(ValueError, match="low-band"):
        neural.NeuralEvidence.load(wide_model).evidence(old, PACK.read_text(), CALIB.read_text(), grading, clip.intended)
    # A v1 model never reads it.
    assert neural.NeuralEvidence.load(model).evidence(old, PACK.read_text(), CALIB.read_text(), grading, clip.intended)


def test_the_gate_check_runs_with_a_wide_model(wide_model, corpus, tmp_path):
    manifest, _ = corpus
    graded = grade(manifest, tmp_path, "--neural", wide_model, "--beta-neural", "0.5")
    assert graded
