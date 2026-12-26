"""Which clips a fit may read: only those of speakers whose corpus split is `calib`, and none that
is still waiting for a listener (`needs_listen`: its label may be wrong, R149)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..contracts.registry import load_corpus_file
from ..manifest import Clip
from ..registry import FittingSelection


class FitError(ValueError):
    """A fit was asked to read what it may not, or has nothing to read."""


def calib_speakers(corpus_toml: str | Path, pack: str | Path | None = None) -> list[str]:
    """The speakers of the corpus whose split is `calib`, in file order."""
    corpus = load_corpus_file(corpus_toml, pack=pack)
    return [s.id for s in corpus.speaker if s.split == "calib"]


def _listened(clips: Sequence[Clip]) -> list[Clip]:
    out = [c for c in clips if not c.needs_listen]
    if clips and not out:
        raise FitError(f"all {len(clips)} clips are waiting for a listener (needs_listen); run tkh review first")
    return out


def fit_clips(clips: Sequence[Clip], allowed: Sequence[str], wanted: Sequence[str] | None) -> list[Clip]:
    """The clips of `wanted` speakers (default: every `allowed` one). A wanted speaker who is not
    in `allowed` (the corpus's calib speakers) is refused: gate and held-out speakers are never
    fitted on (R72)."""
    if not wanted and not allowed:
        raise FitError("no speaker of the corpus is in the calib split; nothing may be fitted on")
    chosen = list(wanted) if wanted else list(allowed)
    refused = [s for s in chosen if s not in allowed]
    if refused:
        raise FitError(f"speaker(s) {', '.join(refused)} are not in the calib split; only calib speakers are fitted on")
    out = [c for c in clips if c.speaker in chosen]
    if not out:
        raise FitError(f"no clips for speaker(s) {', '.join(chosen) or '(none)'}")
    return _listened(out)


def selection_clips(selection: FittingSelection) -> list[Clip]:
    """The grading clips of a selection the registry has cleared for fitting (no gate or heldout
    speaker, every source cleared). A fit reads `calib` speakers only, as from a manifest: a `dev`
    speaker in the selection is refused, never dropped quietly."""
    dev = sorted(q for q, s in selection.speakers.items() if s.split != "calib")
    if dev:
        raise FitError(f"speaker(s) {', '.join(dev)} are not in the calib split; only calib speakers are fitted on")
    return _listened(selection.grading_clips())
