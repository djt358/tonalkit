"""Which split a new volunteer speaker joins (ruling R134, amending R70). Pure: no files.

`gate` until the lect's recorded corpora hold GATE_FIRST gate speakers, so the S1 gate fills first;
after that a pinned hash of the speaker id sends about CALIB_PERCENT% to `calib` (fitting) and the
rest to `gate`. The split is decided once, at intake, and stored in corpus.toml: later intakes and
purges never move a speaker already in."""

from __future__ import annotations

import hashlib

from ..contracts.registry import Split

GATE_FIRST = 6  # gate speakers before any volunteer goes to calib (DJ, 14 Dec)
CALIB_PERCENT = 40  # then: buckets 0..39 calib, 40..99 gate
# Salted so the rule is its own, versioned, and independent of R69's public-corpus hash.
SALT = "tonalkit.volunteer-split.v1/"


def split_bucket(speaker_id: str) -> int:
    """sha256(SALT + id), first 8 bytes big-endian, mod 100. Stable forever: a change would move
    speakers between the gate and the fit."""
    digest = hashlib.sha256(f"{SALT}{speaker_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def volunteer_split(speaker_id: str, gate_speakers: int) -> Split:
    """The split of a new volunteer speaker, given how many gate speakers the lect already has."""
    if gate_speakers < 0:
        raise ValueError(f"gate speakers must be 0 or more, not {gate_speakers}")
    if gate_speakers < GATE_FIRST:
        return "gate"
    return "calib" if split_bucket(speaker_id) < CALIB_PERCENT else "gate"
