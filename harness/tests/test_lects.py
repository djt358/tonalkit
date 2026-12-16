"""contracts.lects: per-lect rules behind one small interface (only cmn so far)."""

import pytest

from tonekit_harness.contracts.lects import LectError, lect_rules


def test_cmn_rules_parse_and_apply_sandhi():
    rules = lect_rules("cmn")
    syllables = rules.parse_pinyin("shuǐ guǒ")
    assert [s.tone for s in syllables] == ["3", "3"]
    assert rules.surface_options(["3", "3"], ["shui", "guo"], "phrase") == {("2", "3")}  # 水果 shuí guǒ


@pytest.mark.parametrize("grew_up_hearing,accent", [
    ("taiwan", "cmn-TW"), ("mainland", "cmn-standard"), ("singapore_malaysia", "cmn-standard"),
    ("hong_kong_macau", "cmn-standard"), ("other", "cmn-standard"), ("prefer_not", "cmn-standard"),
    (None, "cmn-standard"),
])
def test_cmn_default_accent(grew_up_hearing, accent):
    assert lect_rules("cmn").default_accent(grew_up_hearing) == accent


def test_an_unknown_lect_names_the_known_ones():
    with pytest.raises(LectError, match="no rules for lect 'yue'.*cmn, yor"):
        lect_rules("yue")


def test_yor_rules_read_the_tone_marks_and_have_no_sandhi():
    rules = lect_rules("yor")
    syllables = rules.parse_pinyin("ọkọ̀ yìí")
    assert [s.tone for s in syllables] == ["M", "L", "L", "H"]
    # The pack's contextual realisations (H after L rises, ...) are acoustic: the tone ids a
    # card asks for are the written ones, in a phrase as in isolation (R141).
    for context in ("phrase", "isolated"):
        assert rules.surface_options(["M", "L"], ["ọ", "kọ"], context, "ọkọ̀") == {("M", "L")}


@pytest.mark.parametrize("grew_up_hearing", ["nigeria", "benin_togo", "other", "prefer_not", None])
def test_yor_default_accent_is_standard_whatever_the_place(grew_up_hearing):
    assert lect_rules("yor").default_accent(grew_up_hearing) == "yor-standard"


def test_yor_rules_refuse_pinyin():
    with pytest.raises(ValueError, match="not a Yoruba tone mark"):
        lect_rules("yor").parse_pinyin("mǎ")
