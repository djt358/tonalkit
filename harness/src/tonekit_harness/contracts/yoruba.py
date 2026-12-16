"""Standard Yoruba orthography (yor, R141): tone-marked text into syllables with yor pack tone ids
("H", "M", "L"; packs/yor/yor.toml). An acute is high, a grave low, a macron or no mark mid.

Syllables are (C)V or a syllabic nasal: every vowel is a syllable (`àárín` is three), `gb` is one
consonant, and the dot below (ẹ ọ ṣ) is part of the letter. A nasal is a syllable when it carries a
tone mark (`ńlá`) or begins a word before a consonant (`n lọ`); after a vowel and not before one it
only nasalises that vowel (`ọkàn` is two). This is the deck's spelling rule, not a full grammar:
it catches a pinyin mark, a stray consonant or a doubled mark, not a misspelt word."""

from __future__ import annotations

import re
import unicodedata

from .pinyin import Syllable

_TONES = {"́": "H", "̀": "L", "̄": "M"}  # acute, grave, macron
_DOT_BELOW = "̣"
_DOTTED = frozenset("eos")  # ẹ ọ ṣ
_VOWELS = frozenset("aeiou")
_CONSONANTS = frozenset("bdfghjklmnprstwy")
_NASALS = frozenset("mn")
_PUNCTUATION = re.compile(r"[.,!?;:\"“”‘’()\-–]+")


class YorubaError(ValueError):
    """The text is not tone-marked Yoruba; the message names the problem."""


class _Letter:
    __slots__ = ("base", "dot", "tone", "written")

    def __init__(self, base: str) -> None:
        self.base = base
        self.dot = False
        self.tone: str | None = None
        self.written = base

    @property
    def name(self) -> str:
        return unicodedata.normalize("NFC", self.base + (_DOT_BELOW if self.dot else ""))

    @property
    def vowel(self) -> bool:
        return self.base in _VOWELS


def _letters(word: str, text: str) -> list[_Letter]:
    out: list[_Letter] = []
    for ch in word:
        if unicodedata.combining(ch):
            if not out:
                raise YorubaError(f"{text!r}: a mark with no letter under it")
            letter = out[-1]
            letter.written += ch
            if ch == _DOT_BELOW and letter.base in _DOTTED and not letter.dot:
                letter.dot = True
            elif ch in _TONES:
                if letter.tone is not None:
                    raise YorubaError(f"{text!r}: two tone marks on {letter.name!r}")
                if not letter.vowel and letter.base not in _NASALS:
                    raise YorubaError(f"{text!r}: a tone mark on {letter.name!r}, which is not a vowel or a nasal")
                letter.tone = _TONES[ch]
            else:
                raise YorubaError(f"{text!r}: U+{ord(ch):04X} on {letter.name!r} is not a Yoruba tone mark")
        elif ch in _VOWELS or ch in _CONSONANTS:
            out.append(_Letter(ch))
        else:
            raise YorubaError(f"{text!r}: {ch!r} is not a letter of Yoruba")
    return out


def _syllable(letters: list[_Letter], tone: str | None) -> Syllable:
    written = unicodedata.normalize("NFC", "".join(x.written for x in letters))
    base = "".join(x.name for x in letters)
    return Syllable(text=written, base=base, tone=tone or "M")


def _word(word: str, text: str) -> list[Syllable]:
    letters = _letters(word, text)
    out: list[Syllable] = []
    onset: list[_Letter] = []
    i = 0
    while i < len(letters):
        x = letters[i]
        nxt = letters[i + 1] if i + 1 < len(letters) else None
        if x.vowel:
            group = [*onset, x]
            onset = []
            after = letters[i + 2] if i + 2 < len(letters) else None
            # an unmarked nasal after the vowel and not before one only nasalises it
            if nxt is not None and nxt.base == "n" and nxt.tone is None and (after is None or not after.vowel):
                group.append(nxt)
                i += 1
            out.append(_syllable(group, x.tone))
        elif x.base in _NASALS and not onset and (x.tone is not None or nxt is None or not nxt.vowel):
            out.append(_syllable([x], x.tone))  # a syllabic nasal: marked, or word-initial before a consonant
        else:
            onset.append(x)
        i += 1
    if onset:
        stray = "".join(x.name for x in onset)
        raise YorubaError(f"{text!r}: consonants with no vowel after them ({stray!r})")
    return out


def parse_yoruba(text: str) -> list[Syllable]:
    """The syllables of tone-marked Yoruba text, words separated by spaces; capitals and sentence
    punctuation are ignored. Raises `YorubaError` naming the first problem."""
    words = _PUNCTUATION.sub(" ", unicodedata.normalize("NFD", text).lower()).split()
    out = [s for word in words for s in _word(word, text)]
    if not out:
        raise YorubaError(f"{text!r}: no syllables")
    return out
