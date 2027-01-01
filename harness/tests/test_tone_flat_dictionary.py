"""harness/scripts/tone_flat_dictionary.py (R153): MFA's Mandarin dictionary with every tone
made the same, so an alignment made with it cannot place boundaries by tone."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "tone_flat_dictionary.py"


def load():
    spec = importlib.util.spec_from_file_location("tone_flat_dictionary", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


flat = load()


@pytest.mark.parametrize(
    ("phone", "want"),
    [
        ("a˥˩", "a˥"), ("ej˨˩˦", "ej˥"), ("z̩", "z̩˥"), ("ə", "ə˥"), ("i˧˥", "i˥"), ("a˥", "a˥"),
        ("n̩˧˥", "n̩˥˩"), ("ŋ̍˨˩˦", "ŋ̍˥˩"), ("ŋ̍", "ŋ̍˥˩"), ("m̩˨˩˦", "m̩˥"),
        ("k", "k"), ("n", "n"), ("ŋ", "ŋ"), ("j", "j"), ("ʈʂʰ", "ʈʂʰ"), ("ʔ", "ʔ"),
    ],
)  # fmt: skip
def test_every_nucleus_becomes_one_tone_and_consonants_stay(phone, want):
    assert flat.flatten(phone) == want


def test_a_flattened_phone_is_always_in_the_acoustic_models_set():
    for nucleus in flat.NUCLEUS_TONES:
        assert flat.flatten(nucleus) in flat.KNOWN


def test_lines_keep_their_word_and_probabilities_and_drop_duplicates():
    text = "\n".join([
        "给面子\t0.99\t0.12\t1.0\t1.0\tk ej˨˩˦ m j e˥˩ n ts z̩˩",
        "好\t0.8\t0.1\t1.0\t1.0\tx aw˨˩˦",
        "好\t0.2\t0.1\t1.0\t1.0\tx aw˥˩",
        "妈 m a˥",
        "",
    ])  # fmt: skip
    out, kept, dropped = flat.flatten_dictionary(text)
    assert out.splitlines() == [
        "给面子\t0.99\t0.12\t1.0\t1.0\tk ej˥ m j e˥ n ts z̩˥",
        "好\t0.8\t0.1\t1.0\t1.0\tx aw˥",
        "妈\tm a˥",
    ]
    assert (kept, dropped) == (3, 1)


def test_an_unknown_phone_is_refused_by_line():
    with pytest.raises(ValueError, match="line 1"):
        flat.flatten_dictionary("坏\tq a˥\n")


def test_the_cli_writes_the_flat_dictionary(tmp_path, capsys):
    src, out = tmp_path / "in.dict", tmp_path / "out.dict"
    src.write_text("好\tx aw˨˩˦\n好\tx aw˥˩\n", encoding="utf-8")
    assert flat.main([str(src), str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "好\tx aw˥\n"
    assert "1 pronunciations" in capsys.readouterr().out
