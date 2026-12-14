"""Ruling R134: `tkh eval --heard-threshold P` grades with the pack's heard_threshold replaced by P,
so that `--heard-threshold 0` hears every measured syllable as its most likely tone (native tone-ID
as an argmax), without editing the pack on disk."""

from __future__ import annotations

import math
import tomllib
from pathlib import Path

import pytest
from intake_support import tkh
from support import make_clip, write_manifest

from tonekit_harness import calibration

PACK = Path(__file__).resolve().parents[2] / "packs" / "cmn" / "cmn.toml"


def pack_text() -> str:
    return PACK.read_text(encoding="utf-8")


@pytest.mark.parametrize("p", [0.0, 0.25, 0.6, 1.0])
def test_the_threshold_is_replaced_and_nothing_else(p):
    before = pack_text()
    after = calibration.with_heard_threshold(before, p)
    assert tomllib.loads(after)["pack"]["heard_threshold"] == p
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b]
    assert len(changed) <= 1 and all(a.startswith("heard_threshold") for a, _ in changed)
    assert tomllib.loads(after) | {"pack": {}} == tomllib.loads(before) | {"pack": {}}


def test_the_same_threshold_gives_the_same_bytes():
    assert calibration.with_heard_threshold(pack_text(), 0.0) == calibration.with_heard_threshold(pack_text(), 0.0)


@pytest.mark.parametrize("p", [-0.01, 1.01, math.nan, math.inf, -math.inf])
def test_a_threshold_outside_zero_to_one_is_refused(p):
    with pytest.raises(ValueError, match="heard threshold must be in"):
        calibration.with_heard_threshold(pack_text(), p)


def test_a_pack_without_a_heard_threshold_is_refused():
    text = "\n".join(line for line in pack_text().splitlines() if not line.startswith("heard_threshold"))
    with pytest.raises(ValueError, match="no heard_threshold line in the pack's"):
        calibration.with_heard_threshold(text, 0.0)


def test_a_heard_threshold_outside_the_pack_table_is_not_the_one_replaced():
    text = pack_text() + '\n[extra]\nheard_threshold = 0.9\n'
    after = calibration.with_heard_threshold(text, 0.1)
    data = tomllib.loads(after)
    assert data["pack"]["heard_threshold"] == 0.1 and data["extra"]["heard_threshold"] == 0.9


def corpus(tmp_path: Path) -> Path:
    clips = [
        make_clip(tmp_path, f"s{i}", tones, set="sentence", speaker="spk", seed=i, source="aishell-3")
        for i, tones in enumerate([["4", "1", "3"], ["1", "2", "4", "1"], ["2", "4", "1"]])
    ]
    return write_manifest(tmp_path / "manifest.jsonl", clips)


def eval_argv(manifest: Path, report: Path, *extra: str) -> list[str]:
    return [
        "eval", "--manifest", str(manifest), "--pack", str(PACK), "--report", str(report),
        "--no-cache", "--register-from", "speaker", *extra,
    ]  # fmt: skip


def test_eval_at_threshold_zero_hears_every_measured_syllable(tmp_path, capsys):
    report = tmp_path / "r.md"
    code, out, err = tkh(capsys, *eval_argv(corpus(tmp_path), report, "--heard-threshold", "0"))
    assert code == 0, err
    text = report.read_text(encoding="utf-8")
    assert "- heard threshold: 0 (--heard-threshold; the pack says 0.6)" in text
    row = next(line for line in text.splitlines() if line.startswith("| Sentence syllables heard (of measured)"))
    assert "| 1.000 (" in row
    assert "tone-ID" in out


def test_eval_without_the_option_says_the_pack_threshold(tmp_path, capsys):
    report = tmp_path / "r.md"
    code, _, err = tkh(capsys, *eval_argv(corpus(tmp_path), report))
    assert code == 0, err
    assert "- heard threshold: 0.6 (the pack's)" in report.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ["1.5", "-1", "nan", "half"])
def test_eval_refuses_a_threshold_it_cannot_use_and_writes_no_report(tmp_path, capsys, value):
    report = tmp_path / "r.md"
    with pytest.raises(SystemExit) as exc:
        tkh(capsys, *eval_argv(corpus(tmp_path), report, "--heard-threshold", value))
    assert exc.value.code == 2
    assert "--heard-threshold" in capsys.readouterr().err
    assert not report.exists()
