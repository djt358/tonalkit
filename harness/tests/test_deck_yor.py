"""deck_build.yor_deck: the Yoruba prompt deck (R143) from its CSV sources in kit/deck/yor-sources.
Every tone a card asks for is read off the tone marks of its text, so a card's text and its
grading can't disagree; DJ's approvals (R91) work as for the Mandarin deck, and nothing is
approved until a native speaker has read the audit sheet."""

import json
import shutil

import pytest

from tonekit_harness.contracts.deck import load_deck, parse_deck
from tonekit_harness.deck_build.approvals import Approval, write_approvals
from tonekit_harness.deck_build.emit import json_text, toml_text
from tonekit_harness.deck_build.errors import BuildError
from tonekit_harness.deck_build.fingerprint import card_fingerprint
from tonekit_harness.deck_build.ship_check import ship_problems
from tonekit_harness.deck_build.yor_deck import build_yor_deck, is_yor_sources
from tonekit_harness.repo import repo_root

REPO = repo_root()
YOR_SOURCES = REPO / "kit" / "deck" / "yor-sources"
YOR_PACK = REPO / "packs" / "yor" / "yor.toml"
DECK_DIR = REPO / "kit" / "deck"

META = '[deck]\nid = "yor-t"\nlect = "yor"\nversion = 1\ntitle = "Yoruba test"\n'


def write_sources(tmp_path, *, register=None, minimal=None, phrases=None, meta=META):
    src = tmp_path / "src"
    src.mkdir(parents=True)
    (src / "meta.toml").write_text(meta, encoding="utf-8")
    (src / "register.csv").write_text(register or "text,repeat,note,flag\nbá ba bà,8,Three sounds.,\n", encoding="utf-8")
    (src / "minimal.csv").write_text(
        minimal or "group,text,gloss,flag\nm01,ọkọ,husband,\nm01,ọkọ̀,vehicle,\nm01,ọkọ́,hoe,check it\n",
        encoding="utf-8",
    )
    (src / "phrases.csv").write_text(phrases or "text,gloss,flag\nọkọ̀ yìí,this vehicle,\n", encoding="utf-8")
    return src


def cards_by_id(built):
    return {c["id"]: c for c in built.data["card"]}


def test_register_cards_repeat_with_tones_from_the_marks(tmp_path):
    built = build_yor_deck(write_sources(tmp_path))
    register = [c for c in built.data["card"] if c["set"] == "register"]
    assert [c["id"] for c in register] == [f"r{i:02d}" for i in range(1, 9)]
    first = register[0]
    assert first["intended"] == {"id": "r01", "tones": ["H", "M", "L"], "labels": ["ba", "ba", "ba"]}
    assert first["produced_tones"] == ["H", "M", "L"] and first["context"] == "isolated"
    assert first["text"] == first["pinyin"] == first["citation_pinyin"] == "bá ba bà"
    assert first["prompt_note"] == "Three sounds. You'll read this card 8 times in a row."
    assert register[1]["prompt_note"] == "Again, 2 of 8. Three sounds."


def test_minimal_cards_name_each_other_as_distractors(tmp_path):
    cards = cards_by_id(build_yor_deck(write_sources(tmp_path)))
    a, b, c = cards["m01-a"], cards["m01-b"], cards["m01-c"]
    assert [x["set"] for x in (a, b, c)] == ["diag_minimal"] * 3
    assert [x["pair"] for x in (a, b, c)] == ["m01"] * 3
    assert a["intended"] == {"id": "m01-a", "tones": ["M", "M"], "labels": ["ọ", "kọ"]}
    assert b["intended"]["tones"] == ["M", "L"] and c["intended"]["tones"] == ["M", "H"]
    assert [d["id"] for d in a["distractors"]] == ["m01-b", "m01-c"]
    assert a["distractors"][0] == b["intended"]
    assert b["prompt_note"] == "Meaning: vehicle."
    assert all(x["context"] == "isolated" and x["label"] == "correct" for x in (a, b, c))


def test_phrase_cards_are_correct_readings_in_context(tmp_path):
    x = cards_by_id(build_yor_deck(write_sources(tmp_path)))["x01"]
    assert x["set"] == "diag_context" and x["context"] == "phrase" and x["label"] == "correct"
    assert x["intended"]["tones"] == ["M", "L", "L", "H"] and x["produced_tones"] == ["M", "L", "L", "H"]
    assert x["prompt_note"] == "Meaning: this vehicle."


def test_the_order_is_register_then_minimal_sets_then_phrases(tmp_path):
    sets = [c["set"] for c in build_yor_deck(write_sources(tmp_path)).data["card"]]
    assert sets == ["register"] * 8 + ["diag_minimal"] * 3 + ["diag_context"]


def test_every_card_is_unverified_and_flags_reach_the_audit_sheet(tmp_path):
    built = build_yor_deck(write_sources(tmp_path))
    assert {c["status"] for c in built.data["card"]} == {"unverified"}
    assert built.flags == {"m01-c": "check it"}


def test_the_built_deck_passes_the_contract_against_the_yor_pack(tmp_path):
    built = build_yor_deck(write_sources(tmp_path))
    parse_deck(built.data, pack=YOR_PACK)  # raises on any problem
    assert built.deck.deck.lect == "yor"


def test_an_approval_marks_its_card_and_a_changed_card_goes_stale(tmp_path):
    src = write_sources(tmp_path)
    card = cards_by_id(build_yor_deck(src))["m01-b"]
    write_approvals(src / "approvals.csv", [Approval("m01-b", card_fingerprint(card), "approved", "native check")])
    assert cards_by_id(build_yor_deck(src))["m01-b"]["status"] == "approved"
    assert build_yor_deck(src, approvals=False).data["card"][9]["status"] == "unverified"
    # change the gloss: what the volunteer sees changed, so the approval no longer counts
    (src / "minimal.csv").write_text(
        "group,text,gloss,flag\nm01,ọkọ,husband,\nm01,ọkọ̀,boat,\nm01,ọkọ́,hoe,\n", encoding="utf-8"
    )
    built = build_yor_deck(src)
    assert cards_by_id(built)["m01-b"]["status"] == "unverified"
    assert "stale approval m01-b" in built.flags["m01-b"]


def test_a_rejected_card_is_dropped_from_its_set(tmp_path):
    src = write_sources(tmp_path)
    card = cards_by_id(build_yor_deck(src))["m01-c"]
    write_approvals(src / "approvals.csv", [Approval("m01-c", card_fingerprint(card), "rejected")])
    cards = cards_by_id(build_yor_deck(src))
    assert "m01-c" not in cards
    assert [d["id"] for d in cards["m01-a"]["distractors"]] == ["m01-b"]


@pytest.mark.parametrize(
    "which,body,match",
    [
        ("minimal", "group,text,gloss,flag\nm01,ọkǒ,x,\nm01,ọkọ,y,\n", r"minimal.csv:2: .*not a Yoruba tone mark"),
        ("minimal", "group,text,gloss,flag\nm01,ọkọ,,\nm01,ọkọ̀,y,\n", r"minimal.csv:2: gloss is empty"),
        ("minimal", "group,text,gloss,flag\nm01,ọkọ,x,\n", r"minimal set m01 has one word"),
        ("minimal", "group,text,gloss,flag\nm01,ọkọ,x,\nm01,ọkọ,y,\n", r"minimal set m01: ọkọ is there twice"),
        ("minimal", "group,text,gloss,flag\nm01,ọkọ,x,\nm01,igba,y,\n", r"minimal set m01: .*differ in more than tone"),
        ("minimal", "group,text,gloss,flag\nM 1,ọkọ,x,\nM 1,ọkọ̀,y,\n", r"group 'M 1'"),
        ("phrases", "text,gloss,flag\nok yìí,x,\n", r"phrases.csv:2: .*consonants with no vowel"),
        ("register", "text,repeat,note,flag\nbá ba bà,two,x,\n", r"register.csv:2: repeat must be a whole number"),
        ("register", "text,repeat,note,flag\nbá ba bà,0,x,\n", r"register.csv:2: repeat must be a whole number"),
        ("register", "text,note,flag\nbá ba bà,x,\n", r"missing column\(s\) repeat"),
    ],
)
def test_a_bad_source_is_refused_naming_the_place(tmp_path, which, body, match):
    with pytest.raises(BuildError, match=match):
        build_yor_deck(write_sources(tmp_path, **{which: body}))


def test_a_deck_that_is_not_yor_is_refused(tmp_path):
    src = write_sources(tmp_path, meta=META.replace('"yor"', '"cmn"'))
    with pytest.raises(BuildError, match="lect 'cmn'.*not a Yoruba deck"):
        build_yor_deck(src)
    assert not is_yor_sources(src)
    assert is_yor_sources(write_sources(tmp_path / "b"))


def test_the_build_is_deterministic(tmp_path):
    src = write_sources(tmp_path)
    one, two = build_yor_deck(src), build_yor_deck(src)
    assert json_text(one.data) == json_text(two.data) and toml_text(one.data) == toml_text(two.data)


def test_a_draft_deck_says_so_in_both_files_and_never_passes_the_ship_check(tmp_path):
    # R149: open for recording before a native speaker has checked it.
    src = write_sources(tmp_path, meta=META + "draft = true\n")
    built = build_yor_deck(src)
    assert built.deck.deck.draft is True
    assert json.loads(json_text(built.data))["deck"]["draft"] is True and "\ndraft = true\n" in toml_text(built.data)
    assert any("draft" in p for p in ship_problems(built.deck))
    assert build_yor_deck(write_sources(tmp_path / "b")).deck.deck.draft is False


# --- the deck in the repository --------------------------------------------------------------


def test_the_kit_deck_files_are_what_the_sources_build(tmp_path):
    from tonekit_harness.deck_build.audit import audit_markdown

    built = build_yor_deck(YOR_SOURCES)
    deck_id = built.data["deck"]["id"]
    assert (DECK_DIR / f"{deck_id}.json").read_text(encoding="utf-8") == json_text(built.data)
    assert (DECK_DIR / f"{deck_id}.toml").read_text(encoding="utf-8") == toml_text(built.data)
    audit = (DECK_DIR / f"{deck_id}.audit.md").read_text(encoding="utf-8")
    assert audit == audit_markdown(built.data, built.flags), "run `tkh deck build --sources kit/deck/yor-sources`"


def test_the_kit_deck_covers_every_tone_in_every_set():
    deck = load_deck(DECK_DIR / "yor-v1.toml", pack=YOR_PACK)
    for set_ in ("register", "diag_minimal", "diag_context"):
        tones = {t for c in deck.card if c.set == set_ for t in c.intended.tones}
        assert tones == {"H", "M", "L"}, set_


def test_the_kit_deck_is_short_enough_for_about_ten_minutes():
    deck = json.loads((DECK_DIR / "yor-v1.json").read_text(encoding="utf-8"))
    assert 30 <= len(deck["card"]) <= 45


def test_the_kit_deck_is_whole_but_for_approvals():
    """Ship-ready apart from the native speaker's approvals: once approved it ships as it is."""
    deck = load_deck(DECK_DIR / "yor-v1.toml", pack=YOR_PACK)
    problems = [p for p in ship_problems(deck) if "not approved" not in p and "is a draft" not in p]
    assert problems == []


def test_the_yor_sources_copy_cleanly(tmp_path):
    copy = tmp_path / "yor"
    shutil.copytree(YOR_SOURCES, copy)
    assert json_text(build_yor_deck(copy).data) == json_text(build_yor_deck(YOR_SOURCES).data)


# --- tkh deck ----------------------------------------------------------------------------------


def test_tkh_deck_build_picks_the_yor_builder_from_meta_toml(tmp_path, capsys):
    from deck_support import run_deck

    src = write_sources(tmp_path)
    out = tmp_path / "out"
    code, stdout, err = run_deck(capsys, "build", "--sources", str(src), "--out", str(out))
    assert (code, err) == (0, "")
    assert sorted(p.name for p in out.iterdir()) == ["yor-t.audit.md", "yor-t.json", "yor-t.toml"]
    assert "12 cards" in stdout and "approvals: 0 of 12 cards approved" in stdout
    audit = (out / "yor-t.audit.md").read_text(encoding="utf-8")
    assert "| m01-c | diag_minimal | ọkọ́ |" in audit and "check it" in audit


def test_tkh_deck_approve_and_check_work_on_the_yor_deck(tmp_path, capsys):
    from deck_support import run_deck

    src = write_sources(tmp_path)
    out = tmp_path / "out"
    assert run_deck(capsys, "approve", "--sources", str(src), "--all", "--note", "native speaker")[0] == 0
    assert run_deck(capsys, "build", "--sources", str(src), "--out", str(out))[0] == 0
    code, stdout, err = run_deck(capsys, "check", str(out / "yor-t.toml"), "--pack", str(YOR_PACK), "--ship")
    assert (code, err) == (0, ""), err
    assert "ready to ship" in stdout


def test_tkh_deck_check_takes_the_pack_from_the_decks_lect(tmp_path, capsys):
    """A yor deck checked without --pack is checked against packs/yor, not the cmn default."""
    from deck_support import run_deck

    code, stdout, err = run_deck(capsys, "check", str(DECK_DIR / "yor-v1.toml"))
    assert (code, err) == (0, ""), err
    assert stdout.startswith("OK ")
