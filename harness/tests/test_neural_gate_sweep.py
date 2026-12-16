"""harness/scripts/neural_gate_sweep.py (R142): the gate graded at several neural weights, as a
diagnostic table. Synthetic audio and a model trained on synthetic numbers only."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from nn_support import concat, syllables
from support import gate_corpus, write_manifest

from tonekit_harness.evaluate import Result, Syllable
from tonekit_harness.nn import net, train
from tonekit_harness.repo import repo_root

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "neural_gate_sweep.py"
PACK = repo_root() / "packs" / "cmn" / "cmn.toml"
CALIB = repo_root() / "packs" / "cmn" / "cmn.calib.json"


def load():
    spec = importlib.util.spec_from_file_location("neural_gate_sweep", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


sweep = load()


def res(pair: str, label: str, overall: float | None) -> Result:
    return Result(f"{pair}-{label}", "gate", pair, label, "s", overall, 1, 0.0,
                  [Syllable("1", "1", 0.5, 1.0, "Full")], "drill")  # fmt: skip


def test_pair_rank_counts_correct_above_wrong_and_no_score_loses():
    results = [
        res("a", "correct", 0.9), res("a", "tone_error", 0.2),
        res("b", "correct", 0.3), res("b", "tone_error", 0.6),
        res("c", "correct", None), res("c", "tone_error", 0.1),
        res("d", "correct", 0.5),  # half pair: left out
    ]  # fmt: skip
    assert sweep.pair_rank(results) == pytest.approx(1 / 3)
    assert sweep.pair_rank([res("d", "correct", 0.5)]) is None


def test_zero_is_always_swept_and_weights_are_sorted():
    assert sweep._betas("1,0.5") == (0.0, 0.5, 1.0)
    assert sweep._betas("0") == (0.0,)


@pytest.mark.parametrize("bad", ["x", "1,-1"])
def test_bad_weights_are_refused(bad):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        sweep._betas(bad)


@pytest.mark.parametrize("own", ["--neural", "--beta-neural", "--report", "--results"])
def test_the_sweeps_own_options_cannot_be_passed_through(own, tmp_path):
    with pytest.raises(SystemExit):
        sweep.parse_args(["--neural", "m", "--out", str(tmp_path), "--", own, "x"])


def test_a_sweep_writes_one_row_per_weight(tmp_path):
    model = tmp_path / "model"
    data = concat(syllables(200, seed=1), syllables(50, seed=2, split="dev"))
    shape = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))
    opts = train.TrainOptions(epochs=2, batch=32, lr=1e-2, shape=shape)
    train.write(model, train.train(data, opts), data.meta, opts)
    root = tmp_path / "gate"
    root.mkdir()
    manifest = write_manifest(root / "manifest.jsonl", gate_corpus(root))
    out = tmp_path / "sweep"
    code = sweep.main(["--neural", str(model), "--out", str(out), "--betas", "1", "--",
                       "--manifest", str(manifest), "--pack", str(PACK), "--calib", str(CALIB), "--allow-synthetic"])  # fmt: skip
    assert code == 0
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "diagnostic" in summary and "not fitted" in summary
    assert "| 0 |" in summary and "| 1 |" in summary
    for b in ("0", "1"):
        assert (out / f"beta-{b}.md").is_file() and (out / f"beta-{b}.results.json").is_file()
