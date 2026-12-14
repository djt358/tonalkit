"""What `tkh pull` does with each object in the bucket (ruling R135). Pure: the caller supplies
what the data root already holds.

- fetch / refetch: a kit bundle not yet here, or here with other bytes and not yet taken in;
- pulled: here with the same bytes, waiting for `tkh intake`;
- taken_in: its session is already in a corpus;
- purged: its session was purged; never fetched, and the note names the bucket copy still to delete;
- duplicate: the session also sits under quarantine/, which passed PR 33's exact-bundle checks;
- conflict: one code under two decks; a person looks;
- too_large / unexpected: not a kit bundle; left alone."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from .r2 import MAX_OBJECT_BYTES, Listed

PREFIXES = ("quarantine", "inbox")  # inbox/: uploads from before PR 33
_KEY = re.compile(r"(quarantine|inbox)/([a-z0-9][a-z0-9._-]*)/([A-HJ-NP-Z2-9]{6})\.zip")


@dataclass(frozen=True)
class Step:
    key: str
    action: str
    code: str | None = None
    deck: str | None = None
    local: str | None = None  # the file name under the data root's inbox/
    etag: str = ""
    size: int = 0
    note: str = ""


def parse_key(key: str) -> tuple[str, str, str] | None:
    m = _KEY.fullmatch(key)
    if not m or ".." in m.group(2):
        return None
    return m.group(1), m.group(2), m.group(3)


def inbox_name(deck: str, code: str) -> str:
    """The kit's own bundle name, so `tkh purge` and `tkh intake` recognise it."""
    return f"tonalkit-{deck}-{code}.zip"


def _step(o: Listed, action: str, deck: str | None = None, code: str | None = None, note: str = "") -> Step:
    local = inbox_name(deck, code) if deck and code else None
    return Step(o.key, action, code, deck, local, o.etag, o.size, note)


def _decide(o: Listed, deck: str, code: str, in_corpus, purged, inbox) -> Step:
    if code in purged:
        when = purged[code].date().isoformat()
        return _step(o, "purged", deck, code, f"purged on {when}; delete {o.key} from the bucket (R131)")
    if code in in_corpus:
        return _step(o, "taken_in", deck, code, f"already in {', '.join(in_corpus[code])}")
    have = inbox.get(inbox_name(deck, code))
    if have is None:
        return _step(o, "fetch", deck, code)
    return _step(o, "pulled" if have == o.etag else "refetch", deck, code)


def plan(
    objects: Sequence[Listed],
    *,
    in_corpus: Mapping[str, Sequence[str]],  # session code -> the corpora that hold it
    purged: Mapping[str, datetime],  # session code -> when it was purged
    inbox: Mapping[str, str],  # file name in inbox/ -> its MD5
) -> list[Step]:
    parsed: dict[str, tuple[str, str, str]] = {}
    by_code: dict[str, list[Listed]] = defaultdict(list)
    steps: list[Step] = []
    for o in objects:
        p = parse_key(o.key)
        if p is None:
            steps.append(_step(o, "unexpected", note="not a kit bundle key; left alone"))
        elif o.size > MAX_OBJECT_BYTES:
            steps.append(_step(o, "too_large", p[1], p[2], f"{o.size} bytes is over the {MAX_OBJECT_BYTES} cap"))
        else:
            parsed[o.key] = p
            by_code[p[2]].append(o)
    for code, objs in by_code.items():
        decks = {parsed[o.key][1] for o in objs}
        if len(decks) > 1:
            note = f"session {code} is under more than one deck ({', '.join(sorted(decks))}); look before taking either"
            steps.extend(_step(o, "conflict", parsed[o.key][1], code, note) for o in objs)
            continue
        chosen = min(objs, key=lambda o: PREFIXES.index(parsed[o.key][0]))
        for o in objs:
            if o is chosen:
                steps.append(_decide(o, parsed[o.key][1], code, in_corpus, purged, inbox))
            else:
                steps.append(_step(o, "duplicate", parsed[o.key][1], code, f"{chosen.key} is used instead"))
    return sorted(steps, key=lambda s: s.key)
