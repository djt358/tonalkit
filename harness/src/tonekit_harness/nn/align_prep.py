"""`tkh nn align-prep --select SPEC --transcripts SRC --out DIR`: the selected AISHELL-3 clips as a
corpus the Montreal Forced Aligner reads (R152): `DIR/<speaker>/<utterance>.wav`, a link to the
16 kHz clip the harness analyses (so the aligner's times are the analysis's), and beside it
`<utterance>.lab`, the clip's hanzi from the corpus transcript, one per syllable, space-separated.

The hanzi come from the AISHELL-3 download itself (`train/content.txt`, `test/content.txt`), since
the manifest keeps only the pinyin. A clip whose transcript has another syllable count than its
manifest row, or that is not an AISHELL-3 clip, is left out and counted. DIR names clips: keep it
under the data root, and never commit it or the aligner's output."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ..adapt import aishell3
from ..adapt.corpus_files import AdaptError
from ..contracts.registry import RegistryError
from ..data_option import add_data_option, root_from
from ..registry import SelectionError
from ..registry.selection import Selection
from ..registry.runs import selection_from
from ..registry.selectors import add_select_option

SKIP_REASONS = ("not aishell-3", "no transcript", "syllable count")


@dataclass
class Prepared:
    written: int = 0
    skipped: Counter[str] = field(default_factory=Counter)


def prepare(selection: Selection, transcripts: Path, out: Path) -> Prepared:
    found = aishell3.read_corpus(transcripts)
    hanzi = {u.id: u.transcript.hanzi for u in found.utterances if u.transcript is not None}
    done = Prepared()
    for item in selection.items:
        clip = item.clip
        if clip.source != aishell3.SOURCE:
            done.skipped["not aishell-3"] += 1
            continue
        chars = hanzi.get(clip.id)
        if chars is None:
            done.skipped["no transcript"] += 1
            continue
        if len(chars) != len(clip.intended.tones) or len(clip.intended.labels) != len(clip.intended.tones):
            done.skipped["syllable count"] += 1
            continue
        where = out / clip.speaker
        where.mkdir(parents=True, exist_ok=True)
        wav = where / f"{clip.id}.wav"
        if wav.is_symlink() or wav.exists():
            wav.unlink()
        try:
            os.symlink(item.audio_path.resolve(), wav)
        except OSError:  # a filesystem without links
            shutil.copyfile(item.audio_path, wav)
        (where / f"{clip.id}.lab").write_text(" ".join(chars) + "\n", encoding="utf-8")
        done.written += 1
    return done


def _run(args: argparse.Namespace) -> int:
    try:
        selection = selection_from(args.select, root_from(args), args.pack, default_splits=None)
        done = prepare(selection, Path(args.transcripts), Path(args.out))
    except (AdaptError, SelectionError, RegistryError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    skipped = ", ".join(f"{k} {done.skipped[k]}" for k in SKIP_REASONS if done.skipped[k]) or "none"
    print(f"wrote {done.written} clips for the aligner to {args.out}; left out: {skipped}")
    return 0


def register(actions) -> None:
    p = actions.add_parser("align-prep", help="the selected AISHELL-3 clips as a corpus for an external forced aligner (R152)")
    add_select_option(p, "every split")
    add_data_option(p)
    p.add_argument("--pack", required=True, help="the pack the export grades with (checks the corpora's accents)")
    p.add_argument("--transcripts", required=True, help="the AISHELL-3 download (data_aishell3, with spk-info.txt)")
    p.add_argument("--out", required=True, help="corpus directory for the aligner; keep it under the data root: it names clips")
    p.set_defaults(func=_run)
