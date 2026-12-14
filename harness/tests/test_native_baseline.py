"""The native Mandarin baseline (harness/scripts/native_baseline.py, ruling R134): adapt AISHELL-3,
fit on its calib speakers, and grade seed and fitted packs on held-out speakers, with tone-ID at the
pack's heard threshold and as an argmax. Run here on a tiny synthetic download in AISHELL-3's
layout (adapt_support.py): no recording of anyone."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from adapt_support import aishell3_download

from tonekit_harness import metrics
from tonekit_harness.evaluate import Result, Syllable

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "native_baseline.py"


def load():
    spec = importlib.util.spec_from_file_location("native_baseline", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


nb = load()


def acc(confusion: dict[tuple[str, str | None], int]) -> metrics.SentenceAccuracy:
    measured = sum(confusion.values())
    return metrics.SentenceAccuracy(
        clips=1, unscored=0, syllables=measured, heard=measured, agreed=0, measured=measured,
        confusion=tuple(sorted(confusion.items(), key=lambda kv: (kv[0][0], kv[0][1] is None, kv[0][1] or ""))),
    )  # fmt: skip


# ---- the verdict ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "bar", "words"),
    [
        (0.79, 0.80, "below"),
        (0.80, 0.80, "at or above"),
        (0.95, 0.80, "at or above"),
        (0.0, 0.80, "below"),
    ],
)
def test_the_verdict_compares_argmax_tone_id_with_the_bar(value, bar, words):
    assert nb.verdict(value, bar).startswith(f"{value:.3f} is {words} the bar of {bar:.2f}")


def test_no_measured_syllable_is_no_verdict():
    assert nb.verdict(None, 0.80) == "no verdict: no syllable was measured"


def test_the_bar_is_compared_exactly_not_after_rounding():
    assert "below" in nb.verdict(0.7999, 0.80)


# ---- per speaker -------------------------------------------------------------------------------


def res(speaker: str, pairs: list[tuple[str, str | None]]) -> Result:
    syl = [Syllable(expected=e, heard=h, p_correct=0.5, distance=1.0, measured="Full") for e, h in pairs]
    return Result(f"{speaker}-x", "sentence", None, "correct", speaker, 0.5, 1, 1.0, syl, "cold")


def test_per_speaker_tone_id_spread_is_min_median_max():
    results = [
        res("a", [("1", "1"), ("2", "2")]),  # 1.0
        res("b", [("1", "1"), ("2", "3")]),  # 0.5
        res("c", [("1", None), ("2", "3")]),  # 0.0
    ]
    assert nb.speaker_spread(results) == (3, 0.0, 0.5, 1.0)


def test_per_speaker_spread_skips_speakers_with_nothing_measured():
    nothing = Result("d-x", "sentence", None, "correct", "d", None, 1, 1.0,
                     [Syllable("1", None, 0.0, None, "NotMeasured")], "cold")  # fmt: skip
    assert nb.speaker_spread([res("a", [("1", "1")]), nothing]) == (1, 1.0, 1.0, 1.0)
    assert nb.speaker_spread([nothing]) is None


# ---- end to end on a tiny synthetic download ---------------------------------------------------


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    where = tmp_path_factory.mktemp("baseline")
    src = aishell3_download(where / "download")
    data, out = where / "data", where / "data" / "reports" / "native-baseline"
    argv = [str(src), "--data", str(data), "--out", str(out), "--eval-split", "heldout", "--rounds", "1",
            "--per-speaker", "3"]  # fmt: skip
    code = nb.main(argv)
    return code, data, out, argv


def test_the_baseline_writes_four_reports_a_fitted_pack_and_a_summary(run):
    code, _, out, _ = run
    assert code == 0
    for name in ("seed", "seed-argmax", "fitted", "fitted-argmax"):
        assert (out / f"{name}.md").is_file() and (out / f"{name}.results.json").is_file()
    assert (out / "fitted.toml").is_file() and (out / "fitted.calib.json").is_file()
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert summary.startswith("# Native Mandarin baseline (AISHELL-3)")
    for label in ("seed pack", "fitted pack"):
        assert f"| {label} |" in summary
    assert "aishell3:heldout" in summary and "aishell3:calib" in summary
    assert "Verdict (fitted pack, argmax tone-ID):" in summary
    assert "every speaker, first 3 utterances each" in summary


def test_the_summary_numbers_are_the_reports_numbers(run):
    _, _, out, _ = run
    for name in ("seed-argmax", "fitted-argmax"):
        found = nb.accuracy_of(out / f"{name}.results.json")
        assert found.measured > 0
        # argmax: every measured syllable is heard
        assert found.measured_heard == found.measured
        assert f"{found.measured_accuracy:.3f} ({found.measured_agreed}/{found.measured})" in (
            out / "summary.md"
        ).read_text(encoding="utf-8")


def test_a_second_run_reuses_the_adapted_corpus_and_writes_the_same_summary(run, capsys):
    _, data, out, argv = run
    first = (out / "summary.md").read_bytes()
    manifest = data / "corpora" / "aishell3" / "manifest.jsonl"
    before = manifest.stat().st_mtime_ns
    assert nb.main(argv) == 0
    assert manifest.stat().st_mtime_ns == before
    assert "already adapted" in capsys.readouterr().out
    assert (out / "summary.md").read_bytes() == first


def test_a_missing_download_fails_before_writing_anything(tmp_path, capsys):
    out = tmp_path / "out"
    code = nb.main([str(tmp_path / "nope"), "--data", str(tmp_path / "data"), "--out", str(out)])
    assert code == 1
    assert "tkh adapt" in capsys.readouterr().err
    assert not (out / "summary.md").exists()


@pytest.mark.parametrize("bar", ["0", "1.2", "x"])
def test_a_bar_outside_zero_to_one_is_a_usage_error(tmp_path, bar):
    with pytest.raises(SystemExit) as exc:
        nb.main([str(tmp_path), "--bar", bar])
    assert exc.value.code == 2
