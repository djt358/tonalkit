"""`tkh pull` against a data root (ruling R135): list the bucket, decide per object (`plan`), fetch
what is new into `<root>/inbox/` (checked against the listing's size and MD5, written to a temp
name and renamed, so a half-fetched bundle never looks whole), and optionally take each into its
corpus with `tkh intake`, removing it from the inbox once it is in."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..contracts.registry import inbox_dir, load_purge_log, purge_log_path
from ..intake.run import IntakeOptions, IntakeResult, intake_bundle
from ..intake.trace import find_session
from .errors import PullError
from .plan import PREFIXES, Step, parse_key, plan
from .r2 import R2, md5_hex

_MD5 = re.compile(r"[0-9a-f]{32}")
FETCH = frozenset({"fetch", "refetch"})


@dataclass
class PullOutcome:
    steps: list[Step]
    fetched: list[Path] = field(default_factory=list)  # written by this pull
    waiting: list[Path] = field(default_factory=list)  # pulled before, still not taken in
    failed: list[tuple[str, str]] = field(default_factory=list)  # key, why


def _inbox_md5s(inbox: Path) -> dict[str, str]:
    if not inbox.is_dir():
        return {}
    return {p.name: md5_hex(p.read_bytes()) for p in inbox.iterdir() if p.is_file() and p.suffix == ".zip"}


def _in_corpus(root: Path, codes: set[str]) -> dict[str, list[str]]:
    out = {}
    for code in sorted(codes):
        trace = find_session(root, code)
        if trace.corpora:
            out[code] = [t.corpus_id for t in trace.corpora]
    return out


def _checked(step: Step, body: bytes) -> None:
    if len(body) != step.size:
        raise PullError(f"got {len(body)} bytes, the listing says {step.size}")
    if _MD5.fullmatch(step.etag) and md5_hex(body) != step.etag:
        raise PullError("the bytes' MD5 is not the bucket's ETag; nothing kept")


def _write(inbox: Path, step: Step, body: bytes) -> Path:
    inbox.mkdir(parents=True, exist_ok=True)
    final = inbox / step.local
    temp = inbox / f".pull-{step.code}-{os.getpid()}.part"  # named by the code, so purge finds a leftover
    try:
        temp.write_bytes(body)
        os.replace(temp, final)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return final


def pull(root: Path, r2: R2, *, dry_run: bool = False) -> PullOutcome:
    """Raises `PullError` if the bucket cannot be listed (nothing written); a failure fetching one
    object is recorded in `failed` and the others go on."""
    objects = [o for prefix in PREFIXES for o in r2.list(f"{prefix}/")]
    codes = {p[2] for o in objects if (p := parse_key(o.key))}
    purged = {r.session: r.purged_at for r in load_purge_log(purge_log_path(root))}
    inbox = inbox_dir(root)
    steps = plan(objects, in_corpus=_in_corpus(root, codes), purged=purged, inbox=_inbox_md5s(inbox))
    out = PullOutcome(steps, waiting=[inbox / s.local for s in steps if s.action == "pulled"])
    if dry_run:
        return out
    for s in steps:
        if s.action not in FETCH:
            continue
        try:
            body = r2.get(s.key, size=s.size)
            _checked(s, body)
            out.fetched.append(_write(inbox, s, body))
        except (PullError, OSError) as e:
            out.failed.append((s.key, str(e)))
    return out


@dataclass
class IntakeOutcome:
    results: list[IntakeResult] = field(default_factory=list)
    refused: list[tuple[Path, str]] = field(default_factory=list)


def intake_pulled(paths: list[Path], opts: IntakeOptions) -> IntakeOutcome:
    """Each pulled bundle through `tkh intake`; one taken in leaves the inbox (its clips and
    session.json are now in the corpus byte for byte), one refused stays with the reason."""
    from ..intake.cli import REFUSED

    out = IntakeOutcome()
    for path in sorted(paths):
        try:
            result = intake_bundle(path, opts)
        except REFUSED as e:
            out.refused.append((path, str(e)))
            continue
        path.unlink(missing_ok=True)
        out.results.append(result)
    return out
