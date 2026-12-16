"""The Yoruba prompt deck (R141) from its CSV sources (kit/deck/yor-sources):

- `register.csv` (`text, repeat, note, flag`): the warm-up card, read `repeat` times;
- `minimal.csv` (`group, text, gloss, flag`): words that differ only in tone, read on their own;
  each names the others of its group as distractors (R76, R81);
- `phrases.csv` (`text, gloss, flag`): the same words in a short phrase, correct readings only.

Every tone a card asks for is read off its text's tone marks (`contracts.yoruba`), so the text a
volunteer sees and what it is graded against can't disagree. `flag` is what the native speaker
should look at; it goes to the audit sheet only. DJ's approvals (R91) apply as for Mandarin: a card
is `unverified` until its fingerprint is approved. Cards show the text with every tone marked; the
toned spelling is also the deck's `pinyin` (the contract's name for the romanisation)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from ..contracts.deck import Deck, parse_deck
from ..contracts.yoruba import YorubaError, parse_yoruba
from ..repo import repo_root
from .approval_apply import Applied, apply_approvals
from .approvals import FILE as APPROVALS, read_approvals
from .errors import BuildError
from .rows import Row, read_rows

META = "meta.toml"
LECT = "yor"
_GROUP = re.compile(r"m\d{2}")


@dataclass
class YorBuilt:
    data: dict  # {"deck": {...}, "card": [...]}
    deck: Deck
    flags: dict[str, str]
    approvals: Applied
    dropped: list[str] = field(default_factory=list)  # always empty: the yor cards use no newer fields

    def report_lines(self) -> list[str]:
        return self.approvals.report_lines()


def _meta(sources: Path) -> dict:
    path = sources / META
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))["deck"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as e:
        raise BuildError(f"{path}: cannot read the [deck] table ({e})") from e


def is_yor_sources(sources: str | Path) -> bool:
    """Whether `sources` holds a Yoruba deck's sources (its meta.toml says lect yor)."""
    try:
        return _meta(Path(sources)).get("lect") == LECT
    except BuildError:
        return False


def _syllables(row: Row, column: str = "text"):
    try:
        return parse_yoruba(row.need(column))
    except YorubaError as e:
        raise BuildError(f"{row.where}: {e}") from e


def _card(card_id: str, set_: str, row: Row, context: str, note: str) -> dict:
    syllables = _syllables(row)
    text = row.need("text")
    tones = [s.tone for s in syllables]
    return {
        "id": card_id, "set": set_, "label": "correct", "text": text, "pinyin": text, "citation_pinyin": text,
        "context": context, "intended": {"id": card_id, "tones": tones, "labels": [s.base for s in syllables]},
        "produced_tones": list(tones), "distractors": [], "prompt_note": note, "status": "unverified",
    }  # fmt: skip


def _flag(flags: dict[str, str], card_id: str, row: Row) -> None:
    if flag := row.get("flag"):
        flags[card_id] = flag


def _register(path: Path, flags: dict[str, str]) -> list[dict]:
    cards = []
    for row in read_rows(path, required=["text", "repeat", "note"], optional=["flag"]):
        repeat = row.need("repeat")
        if not repeat.isdigit() or int(repeat) < 1:
            raise BuildError(f"{row.where}: repeat must be a whole number of 1 or more, not {repeat!r}")
        n, note = int(repeat), row.need("note")
        for i in range(1, n + 1):
            card_id = f"r{len(cards) + 1:02d}"
            shown = f"{note} You'll read this card {n} times in a row." if i == 1 else f"Again, {i} of {n}. {note}"
            cards.append(_card(card_id, "register", row, "isolated", shown))
            _flag(flags, card_id, row)
    return cards


def _minimal(path: Path, flags: dict[str, str]) -> list[dict]:
    groups: dict[str, list[tuple[Row, dict]]] = {}
    for row in read_rows(path, required=["group", "text", "gloss"], optional=["flag"]):
        group = row.need("group")
        if not _GROUP.fullmatch(group):
            raise BuildError(f"{row.where}: group {group!r} must be m and two digits (m01)")
        members = groups.setdefault(group, [])
        card_id = f"{group}-{chr(ord('a') + len(members))}"
        card = _card(card_id, "diag_minimal", row, "isolated", f"Meaning: {row.need('gloss')}.")
        card["pair"] = group
        members.append((row, card))
        _flag(flags, card_id, row)
    cards = []
    for group, members in groups.items():
        if len(members) < 2:
            raise BuildError(f"{members[0][0].where}: minimal set {group} has one word; a set needs two or more")
        texts = [c["text"] for _, c in members]
        if dup := next((t for t in texts if texts.count(t) > 1), None):
            raise BuildError(f"{path.name}: minimal set {group}: {dup} is there twice")
        bases = {tuple(c["intended"]["labels"]) for _, c in members}
        if len(bases) > 1:
            raise BuildError(f"{path.name}: minimal set {group}: {', '.join(texts)} differ in more than tone")
        for _, card in members:
            card["distractors"] = [dict(c["intended"]) for _, c in members if c is not card]
            cards.append(card)
    return cards


def _phrases(path: Path, flags: dict[str, str]) -> list[dict]:
    cards = []
    for row in read_rows(path, required=["text", "gloss"], optional=["flag"]):
        card_id = f"x{len(cards) + 1:02d}"
        cards.append(_card(card_id, "diag_context", row, "phrase", f"Meaning: {row.need('gloss')}."))
        _flag(flags, card_id, row)
    return cards


def _drop_rejected_distractors(cards: list[dict]) -> list[dict]:
    """A rejected minimal word leaves its set: the others stop naming it as a distractor."""
    present = {c["id"] for c in cards}
    return [{**c, "distractors": [d for d in c["distractors"] if d["id"] in present]} for c in cards]


def build_yor_deck(sources: str | Path, *, approvals: bool = True) -> YorBuilt:
    """The Yoruba deck made from `sources`. `approvals` applies the sources' approvals.csv (R91).
    Raises `BuildError` naming the file and line of a bad source, and `DeckError` if the deck breaks
    the contract against packs/yor/yor.toml."""
    sources = Path(sources)
    meta = _meta(sources)
    if meta.get("lect") != LECT:
        raise BuildError(f"{sources / META}: lect {meta.get('lect')!r}: not a Yoruba deck")
    flags: dict[str, str] = {}
    cards = _register(sources / "register.csv", flags)
    cards += _minimal(sources / "minimal.csv", flags)
    cards += _phrases(sources / "phrases.csv", flags)
    applied = apply_approvals(cards, read_approvals(sources / APPROVALS) if approvals else [])
    for stale in applied.stale:
        flags[stale.approval.card_id] = "; ".join(filter(None, [flags.get(stale.approval.card_id), stale.line()]))
    applied.cards = _drop_rejected_distractors(applied.cards)
    data = {"deck": meta, "card": applied.cards}
    deck = parse_deck(data, pack=repo_root() / "packs" / LECT / f"{LECT}.toml", source="yor deck")
    return YorBuilt(data, deck, flags, applied)
