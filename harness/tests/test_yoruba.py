"""contracts.yoruba: tone-marked Standard Yoruba orthography into syllables with yor pack tone ids
(R143). Every vowel is a syllable; a nasal is a syllable when it is marked or begins a word before
a consonant, and otherwise nasalises the vowel before it."""

import unicodedata

import pytest

from tonekit_harness.contracts.yoruba import YorubaError, parse_yoruba


def tones(text: str) -> list[str]:
    return [s.tone for s in parse_yoruba(text)]


def bases(text: str) -> list[str]:
    return [s.base for s in parse_yoruba(text)]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("bá", ["H"]),
        ("ba", ["M"]),
        ("bà", ["L"]),
        ("bā", ["M"]),  # an explicit mid mark is still mid
        ("ọkọ", ["M", "M"]),
        ("ọkọ̀", ["M", "L"]),
        ("ọkọ́", ["M", "H"]),
        ("ọ̀kọ̀", ["L", "L"]),
        ("ìgbá", ["L", "H"]),
        ("igba", ["M", "M"]),
        ("àárín", ["L", "H", "H"]),  # a long vowel is two syllables
        ("yìí", ["L", "H"]),
        ("ọkàn", ["M", "L"]),  # final n nasalises the vowel: two syllables, not three
        ("ńlá", ["H", "H"]),  # a marked nasal is a syllable
        ("ó ń lọ", ["H", "H", "M"]),
        ("n lọ", ["M", "M"]),  # a word-initial nasal before a consonant is a syllable, mid unmarked
    ],
)
def test_tones_follow_the_marks(text, expected):
    assert tones(text) == expected


def test_bases_drop_the_tone_but_keep_the_dot_below():
    assert bases("ọkọ̀ ẹ̀gbẹ́ ṣá") == ["ọ", "kọ", "ẹ", "gbẹ", "ṣa"]
    assert bases("ọkàn") == ["ọ", "kan"]
    assert bases("ńlá") == ["n", "la"]


def test_composed_and_decomposed_text_read_the_same():
    composed = unicodedata.normalize("NFC", "ẹ̀gbẹ́ ọkọ̀")
    decomposed = unicodedata.normalize("NFD", composed)
    assert parse_yoruba(composed) == parse_yoruba(decomposed)


def test_text_keeps_the_syllable_as_written():
    assert [s.text for s in parse_yoruba("ìgbá")] == [unicodedata.normalize("NFC", t) for t in ("ì", "gbá")]


def test_capitals_and_sentence_punctuation_are_ignored():
    assert tones("Ọkọ̀ yìí.") == ["M", "L", "L", "H"]
    assert bases("Ọkọ̀, ni!") == ["ọ", "kọ", "ni"]


@pytest.mark.parametrize(
    "text,match",
    [
        ("", "no syllables"),
        ("   ", "no syllables"),
        ("bǎ", "not a Yoruba tone mark"),  # caron: a pinyin mark, not a Yoruba one
        ("bá́", "two tone marks"),
        ("ḱa", "tone mark on 'k'"),
        ("cat", "'c' is not a letter of Yoruba"),
        ("xa", "'x' is not a letter of Yoruba"),
        ("ba3", "'3' is not a letter of Yoruba"),
        ("kp", "consonants with no vowel"),
        ("bak", "consonants with no vowel"),
        ("ṣ̀a", "tone mark on 'ṣ'"),
    ],
)
def test_what_is_not_tone_marked_yoruba_is_refused(text, match):
    with pytest.raises(YorubaError, match=match):
        parse_yoruba(text)


def test_an_error_is_a_value_error_like_the_pinyin_one():
    assert issubclass(YorubaError, ValueError)


def test_deterministic():
    assert parse_yoruba("ọ̀wọ̀ ọwọ́") == parse_yoruba("ọ̀wọ̀ ọwọ́")
