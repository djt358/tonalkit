"""How many gate speakers a lect's recorded corpora hold, for R134's split rule. A corpus that
will not load refuses the count: a guess could put a speaker meant for the gate into the fit."""

from __future__ import annotations

import tomllib
from pathlib import Path

from ..contracts.registry import RegistryError, corpus_file_path, load_corpus_file
from ..registry.layout import corpus_ids
from .errors import IntakeError
from .packs import pack_path


def _meta(path: Path) -> dict:
    try:
        meta = tomllib.loads(path.read_text(encoding="utf-8")).get("corpus")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise IntakeError(f"{path}: cannot read it to count the gate's speakers: {e}") from e
    if not isinstance(meta, dict):
        raise IntakeError(f"{path}: no [corpus] table, so the gate's speakers cannot be counted")
    return meta


def gate_speakers(root: Path, lect: str, repo: Path) -> int:
    """Distinct `gate` speakers across the recorded corpora of `lect` under the data root. A
    directory with no corpus.toml yet (a corpus being made) is skipped."""
    found: set[str] = set()
    for corpus_id in corpus_ids(root):
        path = corpus_file_path(root, corpus_id)
        if not path.exists():
            continue
        meta = _meta(path)
        if meta.get("kind") != "recorded" or meta.get("lect") != lect:
            continue
        try:
            corpus = load_corpus_file(path, pack=pack_path(repo, lect))
        except RegistryError as e:
            raise IntakeError(f"cannot count the gate's speakers: {e}") from e
        found.update(s.id for s in corpus.speaker if s.split == "gate")
    return len(found)
