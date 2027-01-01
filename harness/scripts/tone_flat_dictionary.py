"""MFA's Mandarin dictionary with every syllable given the same tone (R153): the leakage control
for the aligner span test (R152).

`mandarin_mfa`'s phones carry tones (a˥, a˥˩, ...), and the dictionary writes each word in its
citation tones, so boundaries MFA places may depend on the tone. Aligning with this dictionary,
every nucleus written in the high level tone (˥; the syllabic nasals n̩ and ŋ̍, which the model
has no level tone for, in ˥˩), gives spans placed without any tone. If the aligned model is as
accurate on these spans, the gain is placement, not the tone leaking into the geometry.

    uv run python scripts/tone_flat_dictionary.py <mandarin_china_mfa.dict> <out.dict>

Then pass `<out.dict>` to `mfa align` in place of `mandarin_china_mfa`. Consonants and glides are
unchanged; pronunciations that become identical are kept once (the first, with its
probabilities)."""

from __future__ import annotations

import argparse
import sys
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from tonekit_harness.nn.aligned import CONSONANTS, GLIDES, NUCLEI, base

# mandarin_china_mfa 3.0's phone set, as its documentation lists it.
PHONES = (
    "a aj aj˥ aj˥˩ aj˧ aj˧˥ aj˨˩˦ aj˩ aw aw˥ aw˥˩ aw˧ aw˧˥ aw˨˩˦ aw˩ a˥ a˥˩ a˧ a˧˥ a˨˩˦ a˩ e ej ej˥ ej˥˩ ej˧ "
    "ej˧˥ ej˨˩˦ ej˩ e˥ e˥˩ e˧ e˧˥ e˨˩˦ e˩ f i i˥ i˥˩ i˧ i˧˥ i˨˩˦ i˩ j k kʰ kʷ l m mʲ m̩˥ m̩˧ m̩˨˩˦ n n̩˥˩ "
    "n̩˧˥ n̩˨˩˦ o ow ow˥ ow˥˩ ow˧ ow˧˥ ow˨˩˦ ow˩ o˥ o˥˩ o˧ o˧˥ o˨˩˦ o˩ p pʰ pʲ pʷ s t ts tsʰ tɕ tɕʰ tɕʷ tʰ "
    "tʲ tʷ u u˥ u˥˩ u˧ u˧˥ u˨˩˦ u˩ w x xʷ y y˥ y˥˩ y˧ y˧˥ y˨˩˦ y˩ z̩ z̩˥ z̩˥˩ z̩˧ z̩˧˥ z̩˨˩˦ z̩˩ ŋ ŋ̍ ŋ̍˥˩ "
    "ŋ̍˧˥ ŋ̍˨˩˦ ɕ ɕʷ ə ə˥ ə˥˩ ə˧ ə˧˥ ə˨˩˦ ə˩ ɥ ɲ ɻ ʂ ʈʂ ʈʂʰ ʎ ʐ ʐ̩ ʐ̩˥ ʐ̩˥˩ ʐ̩˧ ʐ̩˧˥ ʐ̩˨˩˦ ʐ̩˩ ʔ"
)
KNOWN = frozenset(unicodedata.normalize("NFC", p) for p in PHONES.split())
NUCLEUS_TONES = sorted(p for p in KNOWN if base(p) in NUCLEI)
LEVEL, FALLBACK = "˥", "˥˩"


def flatten(phone: str) -> str:
    p = unicodedata.normalize("NFC", phone)
    b = base(p)
    if b in NUCLEI:
        return b + LEVEL if b + LEVEL in KNOWN else b + FALLBACK
    if b in CONSONANTS or b in GLIDES:
        return p
    raise ValueError(f"unknown phone {phone!r}")


def _is_number(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def flatten_dictionary(text: str) -> tuple[str, int, int]:
    """The flattened dictionary, and how many pronunciations were kept and dropped as duplicates."""
    out, seen, dropped = [], set(), 0
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split("\t") if "\t" in line else line.split(" ", 1)
        word, rest = fields[0], fields[1:]
        numbers = [f for f in rest if _is_number(f.strip())]
        phones = " ".join(f for f in rest if not _is_number(f.strip())).split()
        try:
            flat = [flatten(p) for p in phones]
        except ValueError as e:
            raise ValueError(f"line {n}: {e}") from None
        key = (word, tuple(flat))
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append("\t".join([word, *numbers, " ".join(flat)]))
    return "\n".join(out) + "\n", len(out), dropped


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("dictionary", type=Path, help="mandarin_china_mfa.dict (MFA's pretrained_models/dictionary)")
    p.add_argument("out", type=Path, help="the tone-flat dictionary to write")
    args = p.parse_args(argv)
    try:
        text, kept, dropped = flatten_dictionary(args.dictionary.read_text(encoding="utf-8"))
        args.out.write_text(text, encoding="utf-8")
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {kept} pronunciations to {args.out} ({dropped} became duplicates)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
