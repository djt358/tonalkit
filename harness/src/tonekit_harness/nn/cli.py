"""`tkh nn export | train | eval | diagnose | align-prep | spans | segtune`: the neural tone model's offline pipeline (R141)."""

from __future__ import annotations

from . import align_prep, diagnose, evaluate, export, segtune, spans, train


def register(subparsers) -> None:
    p = subparsers.add_parser("nn", help="the neural tone model: export features, train, evaluate (R141)")
    actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    export.register(actions)
    train.register(actions)
    evaluate.register(actions)
    diagnose.register(actions)
    align_prep.register(actions)
    spans.register(actions)
    segtune.register(actions)
