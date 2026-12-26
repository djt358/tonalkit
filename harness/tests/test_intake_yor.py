"""Taking in a Yoruba session (R143, R149): its deck is checked against the yor pack, a draft deck's
unapproved cards are accepted, and every clip of one waits for a native listener."""

import json

import pytest
from intake_support import kit_bundle, kit_session, options, tkh

from tonekit_harness.contracts.bundle import Session
from tonekit_harness.contracts.deck import deck_sha256, parse_deck
from tonekit_harness.contracts.relabel import Decision
from tonekit_harness.fit.select import FitError, fit_clips
from tonekit_harness.intake.errors import IntakeError
from tonekit_harness.intake.rows import join_session
from tonekit_harness.intake.run import intake_bundle
from tonekit_harness.manifest import load
from tonekit_harness.relabel.rules import relabelled
from tonekit_harness.repo import repo_root

DECK_PATH = repo_root() / "kit" / "deck" / "yor-v1.json"
YOR_PACK = repo_root() / "packs" / "yor" / "yor.toml"
CARDS = ["r01", "m01-a", "x01"]
SPEAKER = {"background": "native", "grew_up_hearing": "nigeria", "script": "latin", "reading": "tone_marks"}


def yor_session(code="K7Q2MD"):
    session = kit_session(code, CARDS, ["m01-d"])
    return {**session, "deck": {"id": "yor-v1", "sha256": deck_sha256(DECK_PATH)}, "speaker": SPEAKER}


def yor_deck(**meta):
    data = json.loads(DECK_PATH.read_text(encoding="utf-8"))
    data["deck"] |= meta
    return parse_deck(data, pack=YOR_PACK)


def join(deck):
    return join_session(Session.model_validate(yor_session()), deck, source="volunteer-corpus", path_of=str).rows


def test_a_yoruba_bundle_goes_into_its_own_corpus_with_high_mid_and_low_tones(tmp_path):
    result = intake_bundle(kit_bundle(tmp_path / "in", session=yor_session()), options(tmp_path / "data"))
    assert (result.lect, result.corpus_id, result.pack) == ("yor", "volunteers-yor-v1", YOR_PACK)
    assert result.skipped == ["m01-d"]
    rows = {r.card: r for r in load(result.manifest)}
    assert list(rows) == CARDS
    assert rows["r01"].produced_tones == ["H", "M", "L"] and {r.deck for r in rows.values()} == {"yor-v1"}


def test_intake_says_the_deck_is_a_draft_and_that_its_clips_wait_for_a_listener(tmp_path, capsys):
    code, out, err = tkh(
        capsys, "intake", str(kit_bundle(tmp_path / "in", session=yor_session())), "--data", str(tmp_path / "data")
    )
    assert (code, err) == (0, "")
    assert "draft deck: 3 clips flagged for a native listener" in out


def test_every_clip_of_a_draft_card_needs_a_listen_and_an_approved_one_does_not():
    assert [r.needs_listen for r in join(yor_deck(draft=True))] == [True] * 3
    data = json.loads(DECK_PATH.read_text(encoding="utf-8"))
    for card in data["card"]:
        card["status"] = "approved" if card["id"] == "r01" else "unverified"
    assert [r.needs_listen for r in join(parse_deck(data, pack=YOR_PACK))] == [False, True, True]


def test_unapproved_cards_of_a_deck_that_is_not_a_draft_are_still_refused():
    with pytest.raises(IntakeError, match="not approved.*r01"):
        join(yor_deck(draft=False))


@pytest.mark.parametrize("verdict,tones", [("as_card", None), ("heard", ["H", "H", "L"])])
def test_a_listeners_decision_clears_the_flag(verdict, tones):
    row = join(yor_deck(draft=True))[0]
    at = "2026-12-25T00:00:00Z"
    decision = Decision(clip=row.id, verdict=verdict, tones=tones, decided_at=at)
    after = relabelled(row, decision)
    assert after.needs_listen is False and after.produced_tones == (tones or row.produced_tones)
    assert relabelled(row, None).needs_listen is True
    assert relabelled(row, Decision(clip=row.id, verdict="unclear", decided_at=at)).needs_listen is True


def test_a_fit_never_reads_a_clip_that_is_waiting_for_a_listener():
    rows = join(yor_deck(draft=True))
    heard = rows[0].model_copy(update={"needs_listen": False})
    assert fit_clips([heard, *rows[1:]], [heard.speaker], None) == [heard]
    with pytest.raises(FitError, match="waiting for a listener"):
        fit_clips(rows, [heard.speaker], None)
