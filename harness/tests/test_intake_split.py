"""Intake gives a new volunteer the split R134 picks, counting the gate speakers of every recorded
corpus of the deck's lect under the data root, and never moves a speaker already in."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from intake_support import kit_bundle, options

from tonekit_harness.intake.errors import IntakeError
from tonekit_harness.intake.run import intake_bundle
from tonekit_harness.intake.split import CALIB_PERCENT, GATE_FIRST, split_bucket
from tonekit_harness.intake.split_count import gate_speakers
from tonekit_harness.repo import repo_root

REPO = repo_root()

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def codes(n: int, *, bucket: str | None = None) -> list[str]:
    """`n` session codes; with `bucket` "calib" or "gate", only those whose speaker R134 hashes there."""
    out = []
    for a in ALPHABET:
        for b in ALPHABET:
            code = f"Q{a}{b}222"
            b_ = split_bucket(f"v-{code.lower()}")
            if bucket == "calib" and b_ >= CALIB_PERCENT or bucket == "gate" and b_ < CALIB_PERCENT:
                continue
            out.append(code)
            if len(out) == n:
                return out
    raise AssertionError("not enough codes")


def splits(root: Path, corpus: str = "volunteers-s05-v1") -> dict[str, str]:
    doc = tomllib.loads((root / "corpora" / corpus / "corpus.toml").read_text(encoding="utf-8"))
    return {s["id"]: s["split"] for s in doc.get("speaker", [])}


def write_corpus(root: Path, corpus: str, speakers: list[tuple[str, str]], *, kind="recorded", lect="cmn",
                 source="volunteer-corpus") -> None:  # fmt: skip
    d = root / "corpora" / corpus
    d.mkdir(parents=True)
    lines = [f'[corpus]\nid = "{corpus}"\nsource = "{source}"\nkind = "{kind}"\nlect = "{lect}"\n']
    for sid, split in speakers:
        sessions = f'["{sid[2:].upper()}"]' if sid.startswith("v-") else "[]"
        lines.append(f'[[speaker]]\nid = "{sid}"\nsplit = "{split}"\nsessions = {sessions}\n')
    (d / "corpus.toml").write_text("\n".join(lines), encoding="utf-8")
    (d / "manifest.jsonl").write_text("", encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    return tmp_path / "data"


def test_the_first_six_volunteers_go_to_the_gate_even_if_they_hash_to_calib(tmp_path, root):
    for code in codes(GATE_FIRST, bucket="calib"):
        r = intake_bundle(kit_bundle(tmp_path / code, code), options(root))
        assert r.speaker.split == "gate"
    assert set(splits(root).values()) == {"gate"}


def test_the_seventh_follows_the_hash(tmp_path, root):
    for code in codes(GATE_FIRST, bucket="gate"):
        intake_bundle(kit_bundle(tmp_path / code, code), options(root))
    to_calib = codes(1, bucket="calib")[0]
    to_gate = next(c for c in codes(40, bucket="gate") if f"v-{c.lower()}" not in splits(root))
    assert intake_bundle(kit_bundle(tmp_path / "c", to_calib), options(root)).speaker.split == "calib"
    assert intake_bundle(kit_bundle(tmp_path / "g", to_gate), options(root)).speaker.split == "gate"


def test_gate_speakers_in_other_recorded_corpora_of_the_lect_count(tmp_path, root):
    write_corpus(root, "volunteers-old", [(f"v-{c.lower()}", "gate") for c in codes(GATE_FIRST, bucket="gate")])
    code = codes(1, bucket="calib")[0]
    assert intake_bundle(kit_bundle(tmp_path / "in", code), options(root)).speaker.split == "calib"


@pytest.mark.parametrize(
    ("kind", "lect", "split"),
    [("recorded", "yue", "gate"), ("recorded", "cmn", "calib"), ("recorded", "cmn", "dev"), ("recorded", "cmn", "heldout")],
)
def test_what_does_not_count(root, kind, lect, split):
    """Another lect's gate, and speakers outside the gate, are not this lect's gate. (Public and
    synthetic corpora store R69's hash split, which never says gate.)"""
    speakers = [(f"v-{c.lower()}", split) for c in codes(GATE_FIRST)]
    write_corpus(root, "other", speakers, kind=kind, lect=lect)
    assert gate_speakers(root, "cmn", REPO) == 0


def test_count_is_distinct_speakers_across_corpora(root):
    write_corpus(root, "a", [("v-aaaaaa", "gate"), ("v-bbbbbb", "gate"), ("dj", "dev")])
    write_corpus(root, "b", [("v-cccccc", "gate"), ("v-dddddd", "calib")])
    assert gate_speakers(root, "cmn", REPO) == 3


def test_no_corpora_means_none(root):
    assert gate_speakers(root, "cmn", REPO) == 0


def test_a_corpus_that_will_not_load_refuses_the_count(root):
    """Guessing could put a gate speaker into the fit: refuse, naming the corpus."""
    d = root / "corpora" / "broken"
    d.mkdir(parents=True)
    (d / "corpus.toml").write_text("[corpus\n", encoding="utf-8")
    with pytest.raises(IntakeError, match="broken"):
        gate_speakers(root, "cmn", REPO)


def test_a_directory_without_corpus_toml_is_not_a_corpus_yet(root):
    (root / "corpora" / "empty").mkdir(parents=True)
    assert gate_speakers(root, "cmn", REPO) == 0


def test_a_speaker_already_in_keeps_its_split_when_the_gate_fills(tmp_path, root):
    first = codes(GATE_FIRST + 1, bucket="calib")
    for code in first:
        intake_bundle(kit_bundle(tmp_path / code, code), options(root))
    s = splits(root)
    assert [s[f"v-{c.lower()}"] for c in first] == ["gate"] * GATE_FIRST + ["calib"]
