"""A second rater's disagreements as flags for another listen (ruling R136). Nothing is stored for
them: they are read from the rate batches already under the data root (`key.json` and the
`answers.json` that `tkh rate import` keeps), so purge, which removes a batch that names the
session, removes its flags too. A flag never changes a label.

A clip is flagged while a rater heard, on some syllable, a tone other than the one the manifest
says now, and no decision on it is newer than that import. An excluded clip has nothing to hear."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..intake import layout
from ..relabel.rules import card_tones
from ..relabel.state import CorpusState
from .answers import CANT_TELL


class FlagError(ValueError):
    """A rate batch under the data root could not be read."""


@dataclass(frozen=True)
class Flag:
    rater: str
    batch: str
    heard: list[str | None]  # per syllable: the rater's tone, or None (can't tell, not answered)
    corpus: list[str]  # what the manifest says now
    imported_at: datetime


def _read(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FlagError(f"{path.parent.name}: cannot read {path.name}: {e}") from e
    if not isinstance(doc, dict):
        raise FlagError(f"{path.parent.name}: {path.name} is not a JSON object")
    return doc


def _imported_at(doc: dict, path: Path) -> datetime:
    raw = doc.get("imported_at")
    if isinstance(raw, str):
        try:
            when = datetime.fromisoformat(raw)
        except ValueError as e:
            raise FlagError(f"{path.parent.name}: imported_at {raw!r} is not a time") from e
        return when if when.tzinfo else when.replace(tzinfo=UTC)
    return datetime.fromtimestamp(path.stat().st_mtime, UTC)  # imported before R136 kept the time


def _batches(root: Path, corpus_id: str) -> list[Path]:
    base = layout.review_root(root)
    if not base.is_dir():
        return []
    pattern = re.compile(re.escape(f"rate-{corpus_id}-") + r"[A-Za-z0-9_]{1,20}-\d{3}")
    return sorted(d for d in base.iterdir() if d.is_dir() and pattern.fullmatch(d.name) and (d / "answers.json").is_file())


def relisten_flags(root: Path, state: CorpusState) -> dict[str, list[Flag]]:
    """Clip id -> its open flags, in batch-name order; clips with none are left out."""
    out: dict[str, list[Flag]] = {}
    for d in _batches(root, state.corpus_id):
        key, answers_path = _read(d / "key.json"), d / "answers.json"
        if key.get("corpus") != state.corpus_id:
            continue
        doc = _read(answers_path)
        when = _imported_at(doc, answers_path)
        entries = key.get("clips") or {}
        for a in doc.get("answers") or []:
            entry = entries.get(str(a.get("n"))) if isinstance(a, dict) else None
            st = state.clips.get(entry["clip"]) if entry else None
            if st is None or st.current is None:
                continue
            if st.applied is not None and st.applied.decided_at >= when:
                continue
            now = card_tones(st.current)
            heard = [None if t in (None, CANT_TELL) else t for t in a.get("tones") or []]
            if len(heard) != len(now) or not any(h is not None and h != c for h, c in zip(heard, now, strict=True)):
                continue
            out.setdefault(st.id, []).append(Flag(str(key.get("rater", "")), d.name.removeprefix("rate-"), heard, now, when))
    return out
