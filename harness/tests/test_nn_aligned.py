"""Syllable spans from an independent forced aligner's TextGrid (R152): parsing, splitting the
phone tier into syllables with the transcript's pinyin, and every way a clip is refused."""

from __future__ import annotations

import pytest

from tonekit_harness.nn import aligned
from tonekit_harness.nn.aligned import AlignError, Interval


def textgrid_long(tiers: dict[str, list[tuple[float, float, str]]], xmax: float) -> str:
    lines = ['File type = "ooTextFile"', 'Object class = "TextGrid"', "", "xmin = 0", f"xmax = {xmax}",
             "tiers? <exists>", f"size = {len(tiers)}", "item []:"]  # fmt: skip
    for n, (name, rows) in enumerate(tiers.items(), 1):
        lines += [f"    item [{n}]:", '        class = "IntervalTier"', f'        name = "{name}"',
                  "        xmin = 0", f"        xmax = {xmax}", f"        intervals: size = {len(rows)}"]  # fmt: skip
        for k, (a, b, text) in enumerate(rows, 1):
            quoted = text.replace('"', '""')
            lines += [f"        intervals [{k}]:", f"            xmin = {a}", f"            xmax = {b}",
                      f'            text = "{quoted}"']  # fmt: skip
    return "\n".join(lines) + "\n"


def textgrid_short(tiers: dict[str, list[tuple[float, float, str]]], xmax: float) -> str:
    lines = ['File type = "ooTextFile"', 'Object class = "TextGrid"', "", "0", str(xmax), "<exists>", str(len(tiers))]
    for name, rows in tiers.items():
        lines += ['"IntervalTier"', f'"{name}"', "0", str(xmax), str(len(rows))]
        for a, b, text in rows:
            lines += [str(a), str(b), f'"{text}"']
    return "\n".join(lines) + "\n"


# 给面子 gei3 mian4 zi5, as MFA's Mandarin dictionary writes it: k ej m j e n ts z̩
GEI_MIAN_ZI = [
    (0.00, 0.10, ""),
    (0.10, 0.15, "k"),
    (0.15, 0.30, "ej˨˩˦"),
    (0.30, 0.36, "m"),
    (0.36, 0.40, "j"),
    (0.40, 0.55, "e˥˩"),
    (0.55, 0.62, "n"),
    (0.62, 0.70, "ts"),
    (0.70, 0.80, "z̩"),
    (0.80, 1.00, "sil"),
]


def phones(rows):
    return [Interval(a, b, t) for a, b, t in rows]


# ---- parsing ---------------------------------------------------------------------------------


@pytest.mark.parametrize("write", [textgrid_long, textgrid_short])
def test_both_textgrid_formats_parse_to_the_same_tiers(write):
    tiers = {"words": [(0.0, 0.5, "给"), (0.5, 1.0, "面子")], "phones": GEI_MIAN_ZI}
    grid = aligned.parse_textgrid(write(tiers, 1.0))
    assert grid.xmax == 1.0
    assert grid.tiers["words"] == phones(tiers["words"])
    assert grid.tiers["phones"] == phones(GEI_MIAN_ZI)


def test_a_quote_inside_a_label_is_unescaped():
    grid = aligned.parse_textgrid(textgrid_long({"phones": [(0.0, 1.0, 'say "a"')]}, 1.0))
    assert grid.tiers["phones"][0].text == 'say "a"'


def test_a_utf16_textgrid_with_a_bom_parses():
    text = textgrid_long({"phones": GEI_MIAN_ZI}, 1.0)
    assert aligned.read_textgrid_bytes(text.encode("utf-16")).tiers["phones"] == phones(GEI_MIAN_ZI)
    assert aligned.read_textgrid_bytes(text.encode("utf-8-sig")).tiers["phones"] == phones(GEI_MIAN_ZI)


@pytest.mark.parametrize(
    "text",
    ["", "not a textgrid", 'File type = "ooTextFile"\nObject class = "TextGrid"\n\nxmin = 0\n'],
)
def test_a_broken_textgrid_is_an_align_error(text):
    with pytest.raises(AlignError):
        aligned.parse_textgrid(text)


def test_the_phone_tier_is_found_by_name_or_by_speaker_prefix():
    plain = aligned.parse_textgrid(textgrid_long({"words": [], "phones": GEI_MIAN_ZI}, 1.0))
    prefixed = aligned.parse_textgrid(textgrid_long({"SSB0005 - words": [], "SSB0005 - phones": GEI_MIAN_ZI}, 1.0))
    assert aligned.phone_tier(plain) == aligned.phone_tier(prefixed) == phones(GEI_MIAN_ZI)


def test_a_textgrid_without_a_phone_tier_is_refused():
    with pytest.raises(AlignError, match="phone tier"):
        aligned.phone_tier(aligned.parse_textgrid(textgrid_long({"words": []}, 1.0)))


# ---- phones to syllables ---------------------------------------------------------------------


def test_syllables_run_from_onset_to_coda_and_pauses_are_left_out():
    spans = aligned.syllable_times(phones(GEI_MIAN_ZI), ["gei", "mian", "zi"], part="syllable")
    assert spans == [(0.10, 0.30), (0.30, 0.62), (0.62, 0.80)]


def test_a_rime_starts_at_the_glide_before_the_nucleus_and_keeps_the_coda():
    spans = aligned.syllable_times(phones(GEI_MIAN_ZI), ["gei", "mian", "zi"], part="rime")
    assert spans == [(0.15, 0.30), (0.36, 0.62), (0.70, 0.80)]


def test_a_nasal_between_vowels_goes_where_the_pinyin_says():
    # 大娘 da niang: the n is the second syllable's onset; 安 a + 娜 na: the first n is a coda
    da_niang = phones([(0, 1, "t"), (1, 2, "a˥˩"), (2, 3, "n"), (3, 4, "j"), (4, 5, "a"), (5, 6, "ŋ")])
    assert aligned.syllable_times(da_niang, ["da", "niang"], part="syllable") == [(0, 2), (2, 6)]
    an_na = phones([(0, 1, "a˥"), (1, 2, "n"), (2, 3, "n"), (3, 4, "a˥˩")])
    assert aligned.syllable_times(an_na, ["an", "na"], part="syllable") == [(0, 2), (2, 4)]


def test_er_keeps_its_retroflex_coda_and_a_glottal_onset_is_not_rime():
    er_ben = phones([(0, 1, "ʔ"), (1, 2, "o˨˩˦"), (2, 3, "ɻ"), (3, 4, "p"), (4, 5, "ə˨˩˦"), (5, 6, "n")])
    assert aligned.syllable_times(er_ben, ["er", "ben"], part="syllable") == [(0, 3), (3, 6)]
    assert aligned.syllable_times(er_ben, ["er", "ben"], part="rime") == [(1, 3), (4, 6)]


def test_syllabic_nasals_and_neutral_tones_count_as_nuclei():
    rows = phones([(0, 1, "n̩˧˥"), (1, 2, "t"), (2, 3, "ə"), (3, 4, "m̩˥")])
    assert aligned.syllable_times(rows, ["ng", "de", "m"], part="syllable") == [(0, 1), (1, 3), (3, 4)]


@pytest.mark.parametrize(
    ("rows", "bases", "reason"),
    [
        (GEI_MIAN_ZI, ["gei", "mian"], "nuclei"),
        (GEI_MIAN_ZI, ["gei", "mian", "zi", "le"], "nuclei"),
        ([(0, 1, "k"), (1, 2, "spn"), (2, 3, "a")], ["ka"], "unknown word"),
        ([(0, 1, "t"), (1, 2, "a˥˩"), (2, 3, "t"), (3, 4, "a")], ["dan", "ta"], "coda"),
        ([(0, 1, "t"), (1, 2, "a˥˩")], ["dan"], "coda"),
        ([(0, 1, "t"), (1, 2, "a˥˩"), (2, 3, "n"), (3, 4, "k")], ["dan"], "coda"),
        ([(0, 1, "t"), (1, 2, "a˥˩"), (2, 3, "q")], ["da"], "unknown phone"),
        ([], ["da"], "nuclei"),
    ],
)
def test_a_clip_the_split_cannot_explain_is_refused_with_its_reason(rows, bases, reason):
    with pytest.raises(AlignError) as e:
        aligned.syllable_times(phones(rows), bases, part="syllable")
    assert e.value.reason == reason


def test_an_unknown_part_is_refused():
    with pytest.raises(ValueError, match="part"):
        aligned.syllable_times(phones(GEI_MIAN_ZI), ["gei", "mian", "zi"], part="word")


# ---- seconds to frames -----------------------------------------------------------------------


def test_times_become_10_ms_frames_clamped_to_the_analysis():
    assert aligned.to_frames([(0.10, 0.30), (0.304, 0.626), (0.62, 0.80)], frames=70) == [
        (10, 30), (30, 63), (62, 70)
    ]  # fmt: skip


def test_a_span_that_rounds_to_nothing_is_empty_not_negative():
    assert aligned.to_frames([(0.101, 0.104), (0.9, 1.0)], frames=50) == [(10, 10), (50, 50)]


# ---- one clip end to end ---------------------------------------------------------------------


def test_clip_spans_check_the_grid_covers_the_analysed_audio():
    text = textgrid_long({"phones": GEI_MIAN_ZI}, 1.0)
    assert aligned.clip_spans(text, ["gei", "mian", "zi"], frames=100, part="syllable") == [
        {"start_frame": 10, "end_frame": 30}, {"start_frame": 30, "end_frame": 62}, {"start_frame": 62, "end_frame": 80}
    ]  # fmt: skip
    with pytest.raises(AlignError, match="long"):
        aligned.clip_spans(text, ["gei", "mian", "zi"], frames=150, part="syllable")


def test_the_reason_names_are_a_closed_set():
    for case in ("nuclei", "unknown word", "coda", "no textgrid", "unreadable", "duration", "transcript"):
        assert case in aligned.REASONS
