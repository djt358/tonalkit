"""`tkh rate make --corpus ID --rater CODE [--size N] [--speaker S] [--set S]`: the next blind
batch for a second native rater. `tkh rate import ANSWERS`: read the answers back."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..data_option import add_data_option, root_from
from ..repo import repo_root
from .answers import import_answers
from .batch import DEFAULT_SIZE, SEND, BatchOptions, RateError, make_batch


def _clip_list(path: str | None) -> tuple[str, ...]:
    if path is None:
        return ()
    return tuple(line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip())


def _make(args: argparse.Namespace) -> int:
    try:
        clips = _clip_list(args.clips)
    except OSError as e:
        print(f"error: cannot read the clip list: {e}", file=sys.stderr)
        return 1
    opts = BatchOptions(
        root=root_from(args),
        corpus_id=args.corpus,
        repo=repo_root(),
        rater=args.rater,
        size=args.size,
        speakers=tuple(args.speaker or ()),
        sets=tuple(args.set or ()),
        clips=clips,
    )
    try:
        b = make_batch(opts)
    except (RateError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    send = b.dir / SEND
    print(
        "\n".join(
            [
                f"batch {b.id}: {b.clips} clips for rater {opts.rater}",
                f"  send the rater this folder, privately (AirDrop, or a private share): {send}",
                "  it holds volunteers' voices: never post it or put it anywhere public",
                "  the rater opens index.html in it, rates, taps Save answers and sends you the file",
                "  then, from harness/: uv run tkh rate import ~/Downloads/<the answers file>.json",
            ]
        )
    )
    return 0


def _import(args: argparse.Namespace) -> int:
    try:
        o = import_answers(root_from(args), Path(args.answers))
    except (RateError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    share = "n/a" if o.compared == 0 else f"{100 * o.agreed / o.compared:.1f}%"
    kappa = "n/a" if o.kappa is None else f"{o.kappa:.3f}"
    print(
        f"batch {o.batch}: the rater and the corpus agree on {o.agreed} of {o.compared} syllables ({share}, kappa {kappa}); "
        f"{len(o.disagreements)} disagreements, {o.cant_tell} can't tell, {o.unanswered} not answered\n"
        f"  report: {o.report}\n"
        f"  {o.flagged} clip{'' if o.flagged == 1 else 's'} flagged for another listen; they come first in tkh review "
        "(your labels are unchanged)"
    )
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("rate", help="blind batches for a second native rater, and the answers read back")
    actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    m = actions.add_parser("make", help="the next batch of clips for a rater: a folder to send the rater")
    m.add_argument("--corpus", required=True, metavar="ID", help="the corpus to rate")
    m.add_argument("--rater", required=True, metavar="CODE", help="the rater's initials or another short code, never a name")
    m.add_argument("--size", type=int, default=DEFAULT_SIZE, help=f"clips in the batch (default {DEFAULT_SIZE})")
    m.add_argument("--speaker", action="append", metavar="S", help="only this speaker (id or session code); repeatable")
    m.add_argument("--clips", metavar="FILE",
                   help="only the clips listed in FILE, one id per line (such as tkh nn diagnose --suspects writes)")  # fmt: skip
    m.add_argument("--set", action="append", metavar="S", help="only this card set; repeatable (default: all but register)")
    add_data_option(m)
    m.set_defaults(func=_make)
    i = actions.add_parser("import", help="read a rater's answers file back: agreement and disagreements")
    i.add_argument("answers", metavar="ANSWERS", help="the file the rater's page saved")
    add_data_option(i)
    i.set_defaults(func=_import)
