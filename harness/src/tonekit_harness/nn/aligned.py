"""Syllable spans from an independent forced aligner (R152): the direct test of whether the
engine's own segmentation caps the neural model.

The aligner is the Montreal Forced Aligner (MIT) with its `mandarin_mfa` acoustic model and
`mandarin_china_mfa` dictionary (both CC BY 4.0), run by the project owner outside the harness on
the corpus `tkh nn align-prep` writes. It writes one TextGrid per clip; this module reads its phone
tier and splits it into the transcript's syllables:

- every phone whose base (the phone less its tone letters) is a vowel, a diphthong or a syllabic
  consonant is one syllable's nucleus, so their number must equal the transcript's syllables;
- the phones between two nuclei are the first syllable's coda, as many as its pinyin has (one for
  a final in -n, -ng or er, else none), then the next syllable's onset;
- a syllable runs from its onset's first phone to its coda's last (or its nucleus's); its rime
  from the glides just before the nucleus (j, w, ɥ) to the same end. Silence between phones
  belongs to no syllable.

A clip the split cannot explain is refused with one of `REASONS`, never forced: the export counts
the refusals by reason so a high rate is visible. Nothing here reads audio, and the alignments
(which name clips) stay under the data root."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

FRAME_S = 0.01  # tonalkit-core's hop: 160 samples at 16 kHz
DURATION_TOLERANCE_S = 0.05  # a grid this much longer or shorter than the analysis is another file
PARTS = ("rime", "syllable")

REASONS = (
    "no textgrid",  # the aligner wrote nothing for the clip
    "unreadable",  # not a TextGrid this module reads
    "duration",  # the grid's length is not the analysed audio's
    "transcript",  # the corpus transcript has another syllable count than the manifest row
    "unknown word",  # the aligner had no pronunciation for a word (spn)
    "unknown phone",  # a phone outside MFA's Mandarin phone set
    "nuclei",  # as many nuclei as syllables is the one thing the split needs
    "coda",  # the pinyin and the phones disagree on a syllable's coda
)

TONE_LETTERS = "˥˦˧˨˩"
SILENCE = frozenset({"", "sil", "sp", "<eps>", "SIL"})
UNKNOWN = frozenset({"spn", "<unk>", "SPN"})


def _nfc(items: Sequence[str]) -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", s) for s in items)


# MFA's Mandarin phone set (mandarin_china_mfa 3.0), tone letters stripped.
NUCLEI = _nfc(["a", "aj", "aw", "e", "ej", "i", "o", "ow", "u", "y", "ə", "z̩", "ʐ̩", "m̩", "n̩", "ŋ̍"])
GLIDES = _nfc(["j", "w", "ɥ"])
CODAS = _nfc(["n", "ŋ", "ɻ"])
CONSONANTS = _nfc([
    "f", "k", "kʰ", "kʷ", "l", "m", "mʲ", "n", "p", "pʰ", "pʲ", "pʷ", "s", "t", "ts", "tsʰ", "tɕ", "tɕʰ",
    "tɕʷ", "tʰ", "tʲ", "tʷ", "x", "xʷ", "ŋ", "ɕ", "ɕʷ", "ɲ", "ɻ", "ʂ", "ʈʂ", "ʈʂʰ", "ʎ", "ʐ", "ʔ",
])  # fmt: skip
SYLLABIC_BASES = frozenset({"m", "n", "ng", "hm", "hng"})  # pinyin syllables whose nucleus is a nasal


class AlignError(ValueError):
    """A clip whose alignment gives no spans; `reason` is one of `REASONS`."""

    def __init__(self, reason: str, message: str) -> None:
        assert reason in REASONS, reason
        super().__init__(message)
        self.reason = reason


class Interval(NamedTuple):
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Grid:
    xmax: float
    tiers: dict[str, list[Interval]]


# ---- TextGrid --------------------------------------------------------------------------------

_TOKEN = re.compile(r'"((?:[^"]|"")*)"|(\[\s*\d*\s*\])|(<exists>|<absent>)|(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)')


def read_textgrid_bytes(blob: bytes) -> Grid:
    """A TextGrid file's bytes: UTF-16 with a byte-order mark (Praat's default for non-ASCII) or
    UTF-8."""
    try:
        text = blob.decode("utf-16") if blob[:2] in (b"\xff\xfe", b"\xfe\xff") else blob.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise AlignError("unreadable", f"not UTF-8 or UTF-16 text: {e}") from None
    return parse_textgrid(text)


def parse_textgrid(text: str) -> Grid:
    """Praat's long or short text format: both are the same stream of strings and numbers once
    the long format's `key =` labels and `[n]` indices are dropped. Point tiers are skipped."""
    tokens: list[str | float] = []
    for m in _TOKEN.finditer(text):
        string, index, flag, number = m.groups()
        if string is not None:
            tokens.append(string.replace('""', '"'))
        elif number is not None:
            tokens.append(float(number))
        elif flag is not None:
            tokens.append(flag)
    pos = 0

    def take(kind: type):
        nonlocal pos
        if pos >= len(tokens) or not isinstance(tokens[pos], kind):
            raise AlignError("unreadable", f"not a TextGrid: expected a {kind.__name__} at token {pos}")
        pos += 1
        return tokens[pos - 1]

    if take(str) != "ooTextFile" or take(str) != "TextGrid":
        raise AlignError("unreadable", "not a TextGrid: the header is not ooTextFile / TextGrid")
    take(float)
    xmax = take(float)
    if take(str) != "<exists>":
        return Grid(xmax, {})
    tiers: dict[str, list[Interval]] = {}
    for _ in range(int(take(float))):
        kind, name = take(str), take(str)
        take(float), take(float)
        n = int(take(float))
        if kind == "IntervalTier":
            tiers[name] = [Interval(take(float), take(float), take(str)) for _ in range(n)]
        elif kind == "TextTier":
            for _ in range(n):
                take(float), take(str)
        else:
            raise AlignError("unreadable", f"not a TextGrid: unknown tier class {kind!r}")
    return Grid(xmax, tiers)


def phone_tier(grid: Grid) -> list[Interval]:
    """The tier named `phones`, or `<speaker> - phones` as MFA names it for a multi-speaker run."""
    for name, rows in grid.tiers.items():
        if name == "phones" or name.endswith(" - phones"):
            return rows
    raise AlignError("unreadable", f"no phone tier (tiers: {', '.join(grid.tiers) or 'none'})")


# ---- phones to syllables ---------------------------------------------------------------------


def base(phone: str) -> str:
    return unicodedata.normalize("NFC", phone).rstrip(TONE_LETTERS)


def coda_count(pinyin: str) -> int:
    """How many coda phones MFA writes for a pinyin syllable (toneless, any case)."""
    p = pinyin.lower().rstrip("012345")
    if p in SYLLABIC_BASES:
        return 0
    return 1 if p.endswith(("n", "ng")) or p == "er" else 0


def syllable_times(phones: Sequence[Interval], bases: Sequence[str], *, part: str) -> list[tuple[float, float]]:
    """Each syllable's (start, end) in seconds: its whole extent (`syllable`) or its rime."""
    if part not in PARTS:
        raise ValueError(f"unknown part {part!r} (known: {', '.join(PARTS)})")
    spoken = []
    for p in phones:
        text = p.text.strip()
        if text in UNKNOWN:
            raise AlignError("unknown word", f"the aligner had no pronunciation for a word near {p.start:.2f} s")
        if text in SILENCE:
            continue
        b = base(text)
        if b not in NUCLEI and b not in GLIDES and b not in CONSONANTS:
            raise AlignError("unknown phone", f"unknown phone {text!r} at {p.start:.2f} s")
        spoken.append((p, b))
    nuclei = [k for k, (_, b) in enumerate(spoken) if b in NUCLEI]
    if len(nuclei) != len(bases):
        raise AlignError("nuclei", f"{len(nuclei)} nuclei for {len(bases)} syllables")
    out = []
    onset_from = 0  # the index where the current syllable's onset starts
    for i, k in enumerate(nuclei):
        following = nuclei[i + 1] if i + 1 < len(nuclei) else len(spoken)
        run = spoken[k + 1 : following]
        c = coda_count(bases[i])
        coda = run[:c]
        if len(coda) < c or any(b not in CODAS for _, b in coda):
            raise AlignError("coda", f"syllable {i} ({bases[i]}) needs {c} coda phone(s) in {[b for _, b in run]}")
        if i + 1 == len(nuclei) and len(run) > c:
            raise AlignError("coda", f"phones after the last nucleus: {[b for _, b in run]}")
        onset = spoken[onset_from:k]
        if part == "syllable" or not onset:
            start = (onset[0] if onset else spoken[k])[0].start
        else:
            glides = 0
            while glides < len(onset) and onset[len(onset) - 1 - glides][1] in GLIDES:
                glides += 1
            start = (onset[len(onset) - glides] if glides else spoken[k])[0].start
        end = (coda[-1] if coda else spoken[k])[0].end
        out.append((start, end))
        onset_from = k + 1 + c
    return out


def to_frames(times: Sequence[tuple[float, float]], *, frames: int) -> list[tuple[int, int]]:
    """Seconds to `[start, end)` frames, rounded half up, inside `[0, frames]`; a span never ends
    before it starts."""

    def frame(t: float) -> int:
        return min(max(math.floor(t / FRAME_S + 0.5), 0), frames)

    out = []
    for a, b in times:
        s = frame(a)
        out.append((s, max(frame(b), s)))
    return out


def clip_spans(textgrid: str | bytes, bases: Sequence[str], *, frames: int, part: str) -> list[dict]:
    """The clip's spans as `nn_inputs` reads them, from its TextGrid and its syllables' pinyin."""
    grid = read_textgrid_bytes(textgrid) if isinstance(textgrid, bytes) else parse_textgrid(textgrid)
    audio = frames * FRAME_S
    if abs(grid.xmax - audio) > DURATION_TOLERANCE_S:
        raise AlignError("duration", f"the grid is {grid.xmax:.2f} s long, the analysed audio {audio:.2f} s")
    times = syllable_times(phone_tier(grid), bases, part=part)
    return [{"start_frame": s, "end_frame": e} for s, e in to_frames(times, frames=frames)]
