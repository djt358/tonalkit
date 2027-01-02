"""`tkh eval --segmentation FILE` (R154): grade the volunteer gate with tuned nucleus and decode
settings, to check a tuning does not regress drills and wrong-tone takes. Synthetic audio only."""

from __future__ import annotations

import json

import pytest
from support import gate_corpus, write_manifest

from tonekit_harness import cli, evaluate
from tonekit_harness import segmentation as seg
from tonekit_harness.eval_results import load_results
from tonekit_harness.repo import repo_root

PACK = repo_root() / "packs" / "cmn" / "cmn.toml"
CALIB = repo_root() / "packs" / "cmn" / "cmn.calib.json"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("gate")
    return write_manifest(root / "manifest.jsonl", gate_corpus(root))


def grade(manifest, tmp_path, *extra) -> dict:
    out = tmp_path / f"r{len(list(tmp_path.glob('*.json')))}.json"
    argv = ["eval", "--manifest", str(manifest), "--pack", str(PACK), "--calib", str(CALIB), "--allow-synthetic",
            "--report", str(out.with_suffix(".md")), "--results", str(out), *extra]  # fmt: skip
    assert cli.main(argv) == 0
    return {c.id: (c.overall, [(s.p_correct, s.measured) for s in c.syllables]) for c in load_results(out).clips}


def settings(tmp_path, name, **kw) -> str:
    path = tmp_path / f"{name}.seg.json"
    seg.save(seg.Segmentation(**kw), path)
    return str(path)


def test_default_settings_grade_exactly_as_without(corpus, tmp_path):
    assert grade(corpus, tmp_path) == grade(corpus, tmp_path, "--segmentation", settings(tmp_path, "d"))


def test_decode_settings_reach_the_grader_through_the_calibration(corpus, tmp_path, monkeypatch):
    # One nucleus per syllable in these drills, so the decode costs rarely change a grade: check the
    # calibration the grader is handed instead.
    seen = []
    real = evaluate.run
    monkeypatch.setattr(evaluate, "run", lambda clips, pack, calib, *a, **k: seen.append((calib, k["segmentation"])) or real(clips, pack, calib, *a, **k))
    grade(corpus, tmp_path, "--segmentation", settings(tmp_path, "t", decode={"default_rate_s": 0.08, "insertion_llr": -0.5}))
    (calib, s), = seen
    assert json.loads(calib)["decode"] == {**json.loads(CALIB.read_text())["decode"], "default_rate_s": 0.08, "insertion_llr": -0.5}
    assert s.decode == {"default_rate_s": 0.08, "insertion_llr": -0.5}


def test_nucleus_settings_change_the_grades(corpus, tmp_path):
    plain = grade(corpus, tmp_path)
    tuned = grade(corpus, tmp_path, "--segmentation", settings(tmp_path, "n", dip_db=12.0, min_nucleus_gap=30))
    assert plain.keys() == tuned.keys() and plain != tuned


def test_the_report_names_the_settings(corpus, tmp_path):
    grade(corpus, tmp_path, "--segmentation", settings(tmp_path, "r", dip_db=3.0))
    text = next(tmp_path.glob("*.md")).read_text(encoding="utf-8")
    assert "segmentation" in text and "engine:dip 3, gap 6" in text and "R154" in text


def test_a_bad_file_fails_cleanly(corpus, tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema": "nope"}')
    code = cli.main(["eval", "--manifest", str(corpus), "--pack", str(PACK), "--allow-synthetic",
                     "--report", str(tmp_path / "x.md"), "--segmentation", str(bad)])  # fmt: skip
    assert code == 1 and "tonalkit.segmentation.v1" in capsys.readouterr().err


def test_decode_settings_without_a_calibration_fail_cleanly(corpus, tmp_path, capsys):
    bare = tmp_path / "bare" / "cmn.toml"  # no calibration beside it
    bare.parent.mkdir()
    bare.write_text(PACK.read_text(encoding="utf-8"), encoding="utf-8")
    code = cli.main(["eval", "--manifest", str(corpus), "--pack", str(bare), "--allow-synthetic",
                     "--report", str(tmp_path / "x.md"),
                     "--segmentation", settings(tmp_path, "c", decode={"dur_sigma": 0.6})])  # fmt: skip
    assert code == 1 and "--calib" in capsys.readouterr().err
