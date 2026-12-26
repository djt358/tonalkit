"""harness/scripts/gate_sweep_breakdown.py: a gate sweep's gain split by speaker, and into
separation within a pair against comparability across pairs. Synthetic results only."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from tonekit_harness import metrics
from tonekit_harness.eval_results import results_document, write_results
from tonekit_harness.evaluate import Result, Syllable

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gate_sweep_breakdown.py"


def load():
    spec = importlib.util.spec_from_file_location("gate_sweep_breakdown", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


bd = load()


def res(pair: str, label: str, overall: float | None, speaker: str) -> Result:
    return Result(f"{pair}-{label}", "gate", pair, label, speaker, overall, 1, 0.0,
                  [Syllable("1", "1", 0.5, 1.0, "Full")], "drill")  # fmt: skip


def gate(scores: dict[str, tuple[float | None, float | None]], speaker_of=lambda p: "s/a" if p < "m" else "s/b"):
    out = []
    for pair, (c, w) in scores.items():
        out += [res(pair, "correct", c, speaker_of(pair)), res(pair, "tone_error", w, speaker_of(pair))]
    return out


# Every pair separated by 0.1 but at a different level: a shared threshold works badly.
OFFSET = {p: (0.1 * k + 0.1, 0.1 * k) for k, p in enumerate("abcdwxyz")}
# The same separation, every pair at the same level: the shared threshold works perfectly.
LEVEL = {p: (0.6, 0.5) for p in "abcdwxyz"}


def test_aucs_split_within_pair_from_cross_pair():
    within, cross = bd.aucs(metrics.loo_gate(gate(OFFSET)).outcomes)
    assert within == 1.0 and cross < 0.75
    within, cross = bd.aucs(metrics.loo_gate(gate(LEVEL)).outcomes)
    assert within == 1.0 and cross == 1.0


def test_no_score_loses_and_ties_count_half():
    within, _ = bd.aucs(metrics.loo_gate(gate({"a": (None, 0.1), "b": (0.5, 0.5), "c": (0.9, None)})).outcomes)
    assert within == pytest.approx((0 + 0.5 + 1) / 3)


def test_rows_split_by_the_speaker_of_each_pair():
    row = bd.weight_row(0.0, gate(LEVEL))
    assert [(s.speaker, s.pairs) for s in row.speakers] == [("s/a", 4), ("s/b", 4)]
    assert row.ca == 1.0 and row.wa == 0.0
    assert all(s.ca == 1.0 and s.wa == 0.0 and s.rank == 1.0 for s in row.speakers)


def write_sweep(where: Path, by_beta: dict[float, dict]) -> Path:
    where.mkdir(parents=True)
    for beta, scores in by_beta.items():
        doc = results_document(gate(scores), register_from="rolling", tonekit_py="test")
        write_results(where / f"beta-{beta:g}.results.json", doc)
    return where


def test_changes_from_weight_zero_are_counted_by_speaker_and_kind():
    base, after = bd.weight_row(0.0, gate(OFFSET)), bd.weight_row(1.0, gate(LEVEL))
    got = bd.changed(base, after)
    assert set(got) <= {"s/a", "s/b"}
    total = [sum(v[k] for v in got.values()) for k in range(4)]
    assert total[0] - total[1] == round((after.ca - base.ca) * 8)
    assert total[2] - total[3] == round((after.wa - base.wa) * 8)


def test_the_cli_reports_every_sweep_and_compares_them(tmp_path, capsys):
    a = write_sweep(tmp_path / "real-100", {0.0: OFFSET, 1.0: OFFSET})
    b = write_sweep(tmp_path / "f-full", {0.0: OFFSET, 1.0: LEVEL})
    out = tmp_path / "r.md"
    assert bd.main([str(a), str(b), "--report", str(out)]) == 0
    text = out.read_text()
    assert "| f-full | 1 | 8 | 1.000 | 0.000 | 1.000 | 1.000 |" in text
    assert "## By speaker" in text and "| f-full | 1 | s/b | 4 |" in text
    assert "## Against real-100 at the same β" in text
    assert "| real-100 | 1 |" not in text.split("## Accept decisions")[1].split("## Against")[0]  # nothing changed


def test_a_sweep_without_weight_zero_is_refused(tmp_path, capsys):
    a = write_sweep(tmp_path / "s", {1.0: LEVEL})
    assert bd.main([str(a), "--report", str(tmp_path / "r.md")]) == 1
    assert "beta-0" in capsys.readouterr().err
