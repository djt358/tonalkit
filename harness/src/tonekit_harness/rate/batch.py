"""A rater batch (ruling R133): the clips a second native rater hears, in a folder to send the rater
(`send/`: one page and the clips under opaque numbers), and its key, which stays on this side
(`key.json`: which clip each number is, and the tones the corpus says were spoken).

The batch lives under the data root at `review/rate-<corpus>-<rater>-<NNN>/`. The page shows
nothing that names a speaker or gives the tones away: no session code, no clip id, no corpus id,
no characters (a native reader knows a character's dictionary tone) and only toneless pinyin to
find each syllable. Because the key names the clips, purge removes a batch that holds a session's
clips with the review pages (`intake.review_pages`)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..contracts.relabel import RelabelError
from ..intake import layout
from ..intake.errors import IntakeError
from ..intake.packs import pack_path
from ..relabel.rules import card_tones
from ..relabel.state import ClipState, corpus_state, session_of
from .page import render

KEY_SCHEMA = "tonekit.rater-key.v1"
PAGE_SCHEMA = "tonekit.rater-page.v1"
KEY = "key.json"
SEND = "send"
PAGE = "index.html"
DEFAULT_SIZE = 50
# The register drill is a glide, not a reading: there is no tone to hear.
SKIPPED_SETS = frozenset({"register"})
_RATER = re.compile(r"[A-Za-z0-9_]{1,20}")


class RateError(ValueError):
    """A batch could not be made or answers could not be read; nothing was written."""


@dataclass(frozen=True)
class BatchOptions:
    root: Path  # the data root
    corpus_id: str
    repo: Path
    rater: str  # a short code the rater is known by: initials, never a name
    size: int = DEFAULT_SIZE
    speakers: tuple[str, ...] = ()  # speaker ids or session codes; empty: all
    sets: tuple[str, ...] = ()  # empty: every set but the register drill
    clips: tuple[str, ...] = ()  # only these clip ids (bare or "<corpus>/<id>"); empty: all (R151)


@dataclass(frozen=True)
class Batch:
    id: str  # <corpus>-<rater>-<NNN>
    dir: Path
    clips: int


def batch_dir(root: Path, batch_id: str) -> Path:
    return layout.review_root(root) / f"rate-{batch_id}"


def _numbers(root: Path, corpus_id: str, rater: str) -> list[int]:
    base = layout.review_root(root)
    if not base.is_dir():
        return []
    pattern = re.compile(re.escape(f"rate-{corpus_id}-{rater}-") + r"(\d{3})")
    return sorted(int(m[1]) for d in base.iterdir() if d.is_dir() and (m := pattern.fullmatch(d.name)))


def _sent(root: Path, corpus_id: str, rater: str) -> set[str]:
    out: set[str] = set()
    for n in _numbers(root, corpus_id, rater):
        key = read_key(batch_dir(root, f"{corpus_id}-{rater}-{n:03d}"))
        out |= {e["clip"] for e in key["clips"].values()}
    return out


def read_key(d: Path) -> dict:
    try:
        key = json.loads((d / KEY).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RateError(f"{d / KEY}: cannot read the batch key: {e}") from e
    if not isinstance(key, dict) or key.get("schema") != KEY_SCHEMA or not isinstance(key.get("clips"), dict):
        raise RateError(f"{d / KEY}: not a {KEY_SCHEMA} file")
    return key


def _selected(st: ClipState, opts: BatchOptions) -> bool:
    row = st.current
    if row is None:  # excluded by a relabel
        return False
    wanted = {s.lower() for s in opts.speakers}
    code = (session_of(st.id) or "").lower()
    if wanted and row.speaker.lower() not in wanted and code not in wanted:
        return False
    return row.set in opts.sets if opts.sets else row.set not in SKIPPED_SETS


def _order(batch_id: str, clip_id: str) -> str:
    """A shuffle that is the same for the same batch: the clips sorted by a hash of the batch and
    the clip, so a speaker's cards are not heard in reading order."""
    return hashlib.sha256(f"{batch_id}\n{clip_id}".encode()).hexdigest()


def _tones(repo: Path, lect: str) -> list[dict]:
    try:
        doc = tomllib.loads(pack_path(repo, lect).read_text(encoding="utf-8"))
    except (IntakeError, OSError, ValueError) as e:
        raise RateError(f"cannot read the {lect!r} pack's tones: {e}") from e
    return [{"id": str(t["id"]), "name": str(t.get("name", t["id"]))} for t in doc.get("tone", [])]


def _listed(opts: BatchOptions, known: set[str]) -> set[str]:
    """The clip ids `opts.clips` names, without their corpus prefix. Raises `RateError` naming a
    clip of another corpus or one this corpus does not have."""
    out = set()
    for c in opts.clips:
        corpus, sep, bare = c.rpartition("/")
        if sep and corpus != opts.corpus_id:
            raise RateError(f"clip {c}: not in corpus {opts.corpus_id!r}")
        if bare not in known:
            raise RateError(f"clip {c}: corpus {opts.corpus_id!r} has no such clip")
        out.add(bare)
    return out


def _check(opts: BatchOptions) -> None:
    if not _RATER.fullmatch(opts.rater):
        raise RateError(f"rater {opts.rater!r}: use 1 to 20 letters, digits or _ (initials, not a name)")
    if opts.size < 1:
        raise RateError(f"size {opts.size}: a batch holds at least one clip")


def make_batch(opts: BatchOptions) -> Batch:
    """Make the next batch for `opts.rater`: up to `size` clips of the corpus not yet in one of
    their batches. Raises `RateError` (nothing written) for bad options, an unreadable corpus, no
    clip matching the filters, or every clip already sent."""
    _check(opts)
    try:
        state = corpus_state(opts.root, opts.corpus_id)
    except RelabelError as e:
        raise RateError(str(e)) from e
    listed = _listed(opts, set(state.clips))
    chosen = {cid: st for cid, st in state.clips.items() if (not listed or cid in listed) and _selected(st, opts)}
    if not chosen:
        raise RateError(f"no clips in corpus {opts.corpus_id!r} for the speakers and sets asked for")
    sent = _sent(opts.root, opts.corpus_id, opts.rater)
    left = [cid for cid in chosen if cid not in sent]
    if not left:
        raise RateError(f"rater {opts.rater} has every clip asked for in a batch already")
    n = max(_numbers(opts.root, opts.corpus_id, opts.rater), default=0) + 1
    batch_id = f"{opts.corpus_id}-{opts.rater}-{n:03d}"
    picked = sorted(left, key=lambda cid: _order(batch_id, cid))[: opts.size]
    tones = _tones(opts.repo, state.lect)

    key_clips, page_clips, copies = {}, [], []
    for i, cid in enumerate(picked, start=1):
        row = chosen[cid].current
        assert row is not None  # _selected keeps only clips still in the manifest
        audio = Path(os.path.normpath(state.manifest.parent / row.path))
        if not audio.is_file():
            raise RateError(f"clip {cid}: its audio {audio} is missing")
        said = card_tones(row)
        labels = list(row.intended.labels) + [""] * (len(said) - len(row.intended.labels))
        name = f"clips/{i:03d}.wav"
        key_clips[str(i)] = {"clip": cid, "tones": said, "set": row.set, "label": row.label}
        page_clips.append({"n": i, "audio": name, "syllables": labels[: len(said)]})
        copies.append((audio, name))
    key = {"schema": KEY_SCHEMA, "batch": batch_id, "corpus": opts.corpus_id, "rater": opts.rater,
           "tone_ids": [t["id"] for t in tones], "clips": key_clips}  # fmt: skip
    page = {"schema": PAGE_SCHEMA, "batch": batch_id, "rater": opts.rater, "tones": tones, "clips": page_clips}

    final = batch_dir(opts.root, batch_id)
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".rate-", dir=final.parent))
    try:
        (tmp / SEND / "clips").mkdir(parents=True)
        for src, name in copies:
            shutil.copyfile(src, tmp / SEND / name)
        (tmp / SEND / PAGE).write_text(render(page), encoding="utf-8")
        (tmp / KEY).write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return Batch(id=batch_id, dir=final, clips=len(picked))
