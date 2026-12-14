"""Ruling R121: a public corpus's sentence is one correct reading (intended = produced), never a deck
card and never in a gate; `tkh eval` grades a corpus of them without a verdict and reports how
tonalkit heard their syllables, and `tkh relabel` keeps a sentence one correct reading."""

from __future__ import annotations

import pytest
from intake_support import tkh
from pydantic import ValidationError
from support import make_clip, write_manifest
from test_manifest import row

from tonekit_harness import metrics, report
from tonekit_harness.clearance import Clearance
from tonekit_harness.contracts.deck import Card
from tonekit_harness.contracts.gate import Select
from tonekit_harness.contracts.relabel import Decision
from tonekit_harness.evaluate import Result, Syllable
from tonekit_harness.manifest import Clip
from tonekit_harness.relabel.rules import relabelled

TONES = ["4", "1", "3", "2"]


def sentence(**overrides) -> dict:
    base = row(
        id="SSB00050001",
        path="audio/SSB0005/SSB00050001.wav",
        speaker="SSB0005",
        set="sentence",
        pair=None,
        label="correct",
        intended={"id": "SSB00050001", "tones": TONES, "labels": ["yi", "bei", "shui", "ne"]},
        distractors=[],
        produced_tones=TONES,
        source="aishell-3",
        context="phrase",
    )
    base.update(overrides)
    return base


# ---- the manifest row ------------------------------------------------------------------------


def test_a_sentence_row_validates():
    clip = Clip.model_validate(sentence())
    assert (clip.set, clip.label, clip.pair, clip.produced_tones) == ("sentence", "correct", None, TONES)


@pytest.mark.parametrize(
    "overrides,complaint",
    [
        ({"label": "tone_error"}, "a sentence is 'correct'"),
        ({"produced_tones": ["4", "1", "3", "4"]}, "must equal its intended tones"),
        ({"produced_tones": None}, "must equal its intended tones"),
        ({"pair": "p1"}, "sentences are not paired"),
    ],
)
def test_a_sentence_is_one_correct_unpaired_reading(overrides, complaint):
    with pytest.raises(ValidationError, match=complaint):
        Clip.model_validate(sentence(**overrides))


def test_a_sentence_is_not_a_deck_set_and_no_gate_can_select_it():
    with pytest.raises(ValidationError):
        Select.model_validate({"corpora": ["*"], "kinds": ["public"], "splits": ["calib"], "sets": ["sentence"]})
    assert "sentence" not in Card.model_json_schema()["properties"]["set"]["enum"]


# ---- relabel ---------------------------------------------------------------------------------


def test_a_sentence_heard_otherwise_takes_the_heard_tones_as_its_reading():
    original = Clip.model_validate(sentence())
    heard = ["2", "1", "3", "2"]
    decision = Decision(clip=original.id, verdict="heard", tones=heard, decided_at="2026-10-15T10:00:00Z")
    after = relabelled(original, decision)
    assert after is not None
    assert (after.label, after.produced_tones, after.intended.tones) == ("correct", heard, heard)
    Clip.model_validate(after.model_dump())  # still a valid sentence row


# ---- metrics and the report ------------------------------------------------------------------


def result(cid: str, heard: list[str | None], overall: float | None, set_: str = "sentence") -> Result:
    syllables = [
        Syllable(expected=e, heard=h, p_correct=0.5, distance=1.0, measured="Full") for e, h in zip(TONES, heard)
    ]
    return Result(cid, set_, None, "correct", "s1", overall, 1, 1.0, syllables, "cold")


def test_sentence_accuracy_counts_heard_syllables_heard_as_the_transcript():
    results = [
        result("a", ["4", "1", "3", "2"], 0.8),
        result("b", ["4", "2", None, "2"], None),
        result("m", TONES, 0.9, "diag_minimal"),
    ]
    found = metrics.sentence_accuracy(results)
    assert (found.clips, found.unscored, found.syllables, found.heard, found.agreed) == (2, 1, 8, 7, 6)
    assert found.accuracy == pytest.approx(6 / 7)
    assert metrics.sentence_accuracy([result("m", TONES, 0.9, "diag_minimal")]) is None


def test_sentences_are_never_failures_and_need_no_gate():
    results = [result("a", ["1", "1", "1", "1"], 0.1)]
    assert not metrics.has_gate_clips(results)
    assert metrics.failures(results, None, None) == []
    assert metrics.count_robustness(results, None) is None


def test_a_report_without_gate_clips_has_no_verdict_and_shows_the_sentence_diagnostic(tmp_path):
    out = tmp_path / "r.md"
    sentences = metrics.sentence_accuracy([result("a", ["4", "1", "3", "1"], 0.8)])
    report.write(out, None, None, None, [], clearance=Clearance("gate"), sentences=sentences)
    text = out.read_text(encoding="utf-8")
    assert "**No S1 verdict**" in text and "PASS" not in text and "FAIL" not in text
    assert "| Sentence tone accuracy (sentence; heard syllables) | 0.750 (3/4) |" in text
    assert "## Gate pairs" not in text


# ---- tkh eval over a corpus of sentences -----------------------------------------------------


def test_tkh_eval_grades_a_corpus_of_sentences_without_a_verdict(tmp_path, capsys):
    clips = [
        make_clip(tmp_path, f"s{i}", tones, set="sentence", speaker="spk", seed=i, source="aishell-3")
        for i, tones in enumerate([["4", "1", "3"], ["1", "2", "4", "1"]])
    ]
    manifest = write_manifest(tmp_path / "manifest.jsonl", clips)
    report_path = tmp_path / "report.md"
    code, out, err = tkh(
        capsys, "eval", "--manifest", str(manifest), "--pack", "../packs/cmn/cmn.toml",
        "--report", str(report_path), "--no-cache", "--register-from", "speaker",
    )  # fmt: skip
    assert code == 0, err
    assert out.startswith("S1: no verdict (no gate clips), sentence tone accuracy ")
    text = report_path.read_text(encoding="utf-8")
    assert "**No S1 verdict**" in text and "- clips: sentence 2" in text
    assert "Sentences with no score" in text


# ---- native tone-ID: every measured syllable, and what it was heard as -----------------------


def syl(expected: str, heard: str | None, measured: str = "Full", issues: list[str] | None = None) -> Syllable:
    return Syllable(expected=expected, heard=heard, p_correct=0.5, distance=1.0, measured=measured, issues=issues or [])


def clip_of(cid: str, syllables: list[Syllable], set_: str = "sentence") -> Result:
    return Result(cid, set_, None, "correct", "s1", 0.5, 1, 1.0, syllables, "cold")


MIXED = [
    clip_of("a", [syl("1", "1"), syl("2", "3"), syl("3", None)]),  # heard None: measured, not heard
    clip_of(
        "b",
        [
            syl("4", "4"),
            syl("5", None, measured="NotMeasured"),  # not measured: left out
            syl("3", None, measured="Partial", issues=["NoNucleus"]),  # fallback (R102): left out
            syl("2", "2", measured="Partial", issues=["TooShort"]),  # partial: measured
        ],
    ),
    clip_of("m", [syl("1", "4")], "diag_minimal"),  # not a sentence: left out
]


def test_sentence_tone_id_counts_every_measured_syllable_and_unheard_ones_as_wrong():
    found = metrics.sentence_accuracy(MIXED)
    assert found.syllables == 7 and found.heard == 4 and found.agreed == 3
    assert found.measured == 5
    assert found.measured_accuracy == pytest.approx(3 / 5)
    assert found.accuracy == pytest.approx(3 / 4)


def test_sentence_confusion_is_expected_against_heard_over_measured_syllables_only():
    found = metrics.sentence_accuracy(MIXED)
    assert found.confusion == (
        (("1", "1"), 1),
        (("2", "2"), 1),
        (("2", "3"), 1),
        (("3", None), 1),
        (("4", "4"), 1),
    )
    assert sum(n for _, n in found.confusion) == found.measured


def test_sentence_per_tone_recall_is_over_measured_syllables_of_that_tone():
    found = metrics.sentence_accuracy(MIXED)
    assert found.per_tone() == (("1", 1, 1), ("2", 2, 1), ("3", 1, 0), ("4", 1, 1))


def test_sentence_confusion_does_not_depend_on_the_order_of_clips():
    forward = metrics.sentence_accuracy(MIXED)
    backward = metrics.sentence_accuracy(list(reversed(MIXED)))
    assert forward == backward


def test_sentence_tone_id_with_nothing_measured_is_none_not_zero():
    found = metrics.sentence_accuracy([clip_of("x", [syl("1", None, measured="NotMeasured")])])
    assert found.measured == 0 and found.measured_accuracy is None
    assert found.confusion == () and found.per_tone() == ()


def test_the_report_shows_native_tone_id_and_the_confusion_matrix(tmp_path):
    out = tmp_path / "r.md"
    report.write(out, None, None, None, [], clearance=Clearance("gate"), sentences=metrics.sentence_accuracy(MIXED))
    text = out.read_text(encoding="utf-8")
    assert "| Sentence tone-ID (sentence; measured syllables, not heard counts as wrong) | 0.600 (3/5) |" in text
    assert "| Sentence syllables heard (of measured) | 0.800 (4/5) |" in text
    assert "## Sentence tones" in text
    assert "| Expected | Measured | Heard as expected | Recall | 1 | 2 | 3 | 4 | 5 | not heard |" in text
    assert "| 2 | 2 | 1 | 0.500 | 0 | 1 | 1 | 0 | 0 | 0 |" in text
    assert "| 3 | 1 | 0 | 0.000 | 0 | 0 | 0 | 0 | 0 | 1 |" in text


def test_a_report_without_sentences_has_no_sentence_tones_section(tmp_path):
    out = tmp_path / "r.md"
    report.write(out, None, None, None, [], clearance=Clearance("gate"), sentences=None)
    assert "## Sentence tones" not in out.read_text(encoding="utf-8")


def test_the_report_is_the_same_bytes_for_the_same_results(tmp_path):
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    for path, results in ((a, MIXED), (b, list(reversed(MIXED)))):
        report.write(path, None, None, None, [], clearance=Clearance("gate"), sentences=metrics.sentence_accuracy(results))
    assert a.read_bytes() == b.read_bytes()


def test_the_summary_line_gives_tone_id_over_measured_syllables():
    from tonekit_harness.evaluate import sentence_note

    note = sentence_note(metrics.sentence_accuracy(MIXED))
    assert note == ", sentence tone accuracy 0.750 (4 heard syllables), tone-ID 0.600 (5 measured syllables)"


def test_the_summary_line_gives_tone_id_even_when_no_syllable_was_heard():
    from tonekit_harness.evaluate import sentence_note

    unheard = [clip_of("u", [syl("1", None), syl("2", None)])]
    assert sentence_note(metrics.sentence_accuracy(unheard)) == ", tone-ID 0.000 (2 measured syllables)"
