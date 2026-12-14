"""`tkh pull [--intake] [--dry-run] [--bucket B] [--data DIR]`: volunteer bundles from the private
R2 bucket into the data root's inbox, and with `--intake` into their corpora (ruling R135).

Credentials come from TONALKIT_R2_ACCOUNT_ID, TONALKIT_R2_ACCESS_KEY_ID and
TONALKIT_R2_SECRET_ACCESS_KEY: an R2 API token with Object Read only, on the one bucket."""

from __future__ import annotations

import argparse
import os
import shlex
import sys

from .. import clearance
from ..contracts.registry import RegistryError
from ..data_option import add_data_option, root_from
from ..intake.run import IntakeOptions
from ..intake.summary import bundle_lines, next_lines
from ..provenance import ProvenanceError
from ..repo import repo_root
from .errors import PullError
from .r2 import DEFAULT_BUCKET, R2, R2Config
from .run import intake_pulled, pull
from .transport import urllib_get

TRANSPORT = urllib_get  # tests swap in a fake bucket

_SAY = {
    "fetch": "fetched",
    "refetch": "fetched again (changed in the bucket, not yet taken in)",
    "pulled": "already pulled, waiting in inbox/",
    "taken_in": "already taken in",
    "purged": "purged",
    "duplicate": "duplicate",
    "conflict": "conflict",
    "too_large": "too large, left alone",
    "unexpected": "left alone",
}
_DRY = {"fetch": "would fetch", "refetch": "would fetch again"}


def _step_line(s, dry: bool) -> str:
    verb = _DRY.get(s.action, _SAY[s.action]) if dry else _SAY[s.action]
    return f"  {verb} {s.key}" + (f": {s.note}" if s.note else "")


def _rate_lines(corpora: list[str]) -> list[str]:
    return [
        "  a second listener for the new clips (R133): "
        + shlex.join(["uv", "run", "tkh", "rate", "make", "--corpus", c, "--rater", "<code>"])
        for c in corpora
    ]


def _run(args: argparse.Namespace) -> int:
    try:
        root = root_from(args)
        r2 = R2(R2Config.from_env(os.environ, bucket=args.bucket), TRANSPORT)
        out = pull(root, r2, dry_run=args.dry_run)
    except (PullError, RegistryError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    failed = set()
    print(f"bucket {args.bucket}: {len(out.steps)} objects")
    for s in out.steps:
        if s.action in ("fetch", "refetch") and not args.dry_run and any(k == s.key for k, _ in out.failed):
            continue
        print(_step_line(s, args.dry_run))
    for key, why in out.failed:
        print(f"error: {key}: {why}", file=sys.stderr)
        failed.add(key)
    ready = out.fetched + out.waiting
    if args.dry_run or not ready:
        return 1 if failed else 0
    if not args.intake:
        paths = shlex.join(str(p) for p in ready)
        print(f"\nnext, from harness/: uv run tkh intake --data {shlex.quote(str(root))} {paths}")
        print("  (or run tkh pull --intake)")
        return 1 if failed else 0
    try:
        opts = IntakeOptions(root=root, repo=repo_root(), register=clearance.read_register(None))
    except (RegistryError, ProvenanceError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    done = intake_pulled(ready, opts)
    for r in done.results:
        print("\n".join(bundle_lines(r, opts.register)))
    for path, why in done.refused:
        print(f"error: {path}: {why} (it stays in inbox/)", file=sys.stderr)
    if done.results:
        print("\n".join(next_lines(done.results, root)))
        print("\n".join(_rate_lines(sorted({r.corpus_id for r in done.results}))))
    return 1 if failed or done.refused else 0


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "pull", help="fetch volunteer bundles from the private R2 bucket into the data root's inbox"
    )
    p.add_argument("--bucket", default=DEFAULT_BUCKET, help=f"R2 bucket (default {DEFAULT_BUCKET})")
    p.add_argument("--intake", action="store_true", help="then take each into its corpus (tkh intake)")
    p.add_argument("--dry-run", action="store_true", help="list what would be fetched; write nothing")
    add_data_option(p)
    p.set_defaults(func=_run)
