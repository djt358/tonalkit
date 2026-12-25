"""R143: the Yoruba volunteer text (kit/copy.yor.json, kit/CONSENT.yor.md, kit/GUIDE.yor.md). The same
rules as the Mandarin text, and the same promises word for word: only what is recorded and why
differ, so PROMISES.md covers both and the consent version (v2.0.0) means the same promises."""

import json
import re

import pytest
from kit_support import CONSENT, KIT, copy, text
from test_kit_consent import BULLET, HEADING, MAX_CONSENT_WORDS, MAX_GUIDE_WORDS, SECTIONS, spoken_words
from test_kit_copy import JARGON, SCREENS

from tonekit_harness.contracts.bundle import SpeakerInfo

COPY_YOR = KIT / "copy.yor.json"
CONSENT_YOR = KIT / "CONSENT.yor.md"
GUIDE_YOR = KIT / "GUIDE.yor.md"

ENUMS = {
    "background": ["native", "heritage", "learner", "prefer_not"],
    "grew_up_hearing": ["nigeria", "benin_togo", "other", "prefer_not"],
}
# Promises: every section after "Why" is the Mandarin consent's, byte for byte.
SAME_AS_MANDARIN = SECTIONS[2:]


def yor_copy() -> dict[str, str]:
    return json.loads(text(COPY_YOR))


def section(markdown: str, heading: str) -> str:
    return markdown.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def yor_volunteer_text() -> str:
    return "\n".join([text(GUIDE_YOR), text(CONSENT_YOR), *yor_copy().values()])


# --- copy --------------------------------------------------------------------------------------


def test_the_keys_are_every_screen_and_the_yoruba_questions():
    screens = {f"{s}.{n}" for s, names in SCREENS.items() for n in names}
    questions = {f"background.{f}.{v}" for f, values in ENUMS.items() for v in values}
    labels = {f"background.{f}.label" for f in ENUMS}
    assert set(yor_copy()) == screens | questions | labels


def test_every_value_is_a_plain_one_line_string():
    for key, value in yor_copy().items():
        assert isinstance(value, str) and value and value.strip() == value and "\n" not in value, key


def test_the_placeholders_are_the_mandarin_ones():
    for key, value in yor_copy().items():
        mandarin = copy().get(key, "")  # a Yoruba question's labels have none, like Mandarin's
        assert set(re.findall(r"\{(\w+)\}", value)) == set(re.findall(r"\{(\w+)\}", mandarin)), key


def test_nothing_says_mandarin_chinese_or_iphone_only():
    for key, value in yor_copy().items():
        assert not re.search(r"Mandarin|Chinese|pinyin|characters|简|繁|在Safari", value), key
        assert "Safari" not in value or "Chrome" in value, f"{key}: Android phones use Chrome"


def test_both_questions_can_be_declined_and_the_intro_says_so():
    values = yor_copy()
    for field in ENUMS:
        assert values[f"background.{field}.prefer_not"] == "Prefer not to say"
    assert "Prefer not to say on both" in values["background.intro"]


def test_the_place_question_is_coarse():
    # Minimal data: a country-sized place, never a town, state or dialect.
    assert [k.split(".")[2] for k in yor_copy() if k.startswith("background.grew_up_hearing.") and not k.endswith("label")] == [
        "nigeria", "benin_togo", "other", "prefer_not",
    ]  # fmt: skip


def test_the_welcome_does_not_promise_cards_that_look_wrong():
    # The Mandarin deck has deliberate error cards; Yoruba v1 has none (R143).
    assert "off on purpose" not in yor_copy()["welcome.body"]
    assert "about 40" in yor_copy()["welcome.body"] and "about 10 minutes" in yor_copy()["welcome.body"]


def test_the_draft_says_so_and_asks_for_wrong_cards_to_be_skipped():
    # R149: a skip is recorded by card, so it tells us which cards to fix.
    welcome = yor_copy()["welcome.body"]
    assert "first draft" in welcome and "looks wrong" in welcome and yor_copy()["card.skip"] in welcome
    assert "first draft" in text(GUIDE_YOR) and "skip it" in text(GUIDE_YOR)


def test_the_lines_that_do_not_depend_on_the_language_are_the_mandarin_ones():
    kept = ["card.progress", "card.note", "card.phrase_hint", "done.delete_confirm", "done.delete_confirm_unsent",
            "send.failed", "send.refused", "consent.agree"]  # fmt: skip
    for key in kept:
        assert yor_copy()[key] == copy()[key], key


@pytest.mark.parametrize("word", JARGON)
def test_nothing_a_yoruba_volunteer_reads_is_jargon(word):
    assert not re.search(rf"\b{re.escape(word)}", yor_volunteer_text().lower())


# --- consent -----------------------------------------------------------------------------------


def body() -> str:
    return text(CONSENT_YOR).split("\n", 1)[1]


def test_the_version_is_the_mandarin_consents():
    assert text(CONSENT_YOR).split("\n", 1)[0] == text(CONSENT).split("\n", 1)[0] == "<!-- consent: v2.0.0 -->"


def test_the_sections_are_the_brief_and_the_promises_are_the_mandarin_ones_word_for_word():
    headings = [line.removeprefix("## ") for line in body().splitlines() if line.startswith("## ")]
    assert headings == SECTIONS
    for heading in SAME_AS_MANDARIN:
        assert section(body(), heading) == section(text(CONSENT), heading), heading


def test_what_is_recorded_names_the_two_questions_and_no_mandarin():
    recorded = section(body(), "What we record")
    assert "Two quick answers: your Yorùbá background and where you mostly heard Yorùbá growing up." in recorded
    assert "**Prefer not to say** on both" in recorded
    assert "about 40" in recorded and "iPhone" not in recorded
    assert "Mandarin" not in body() and "pinyin" not in body()


def test_why_keeps_the_decided_use():
    assert "test the checker on real voices and tune its settings" in section(body(), "Why")  # R72


def test_the_consent_fits_and_uses_only_the_renderers_markdown():
    assert spoken_words(body()) <= MAX_CONSENT_WORDS
    for line in body().splitlines():
        if line.startswith("#"):
            assert HEADING.fullmatch(line), line
        elif line.startswith("-"):
            assert BULLET.fullmatch(line), line


def test_the_consent_ends_on_the_agree_button():
    assert f"**{yor_copy()['consent.agree']}**" in body().strip().splitlines()[-1]


# --- the message the volunteer sends ------------------------------------------------------------


def test_the_guide_is_a_plain_message_with_the_short_link():
    guide = text(GUIDE_YOR)
    assert spoken_words(guide) <= MAX_GUIDE_WORDS
    assert not re.search(r"^#|\*\*|`|\]\(", guide, re.M)
    assert "https://tonalkit.tech/yoruba" in guide.splitlines()


def test_the_guide_names_both_phones_and_how_to_share_one():
    guide = text(GUIDE_YOR)
    assert "Android" in guide and "iPhone" in guide and "Chrome" in guide and "Safari" in guide
    assert f"Tap {yor_copy()['send.button']}" in guide
    assert yor_copy()["done.delete"] in guide  # one phone, several people: delete before the next one


def test_the_guide_promises_nothing_the_consent_does_not():
    guide = text(GUIDE_YOR)
    assert "never be published" in guide and "Full details are on the consent screen" in guide


# --- the session contract --------------------------------------------------------------------


def test_a_yoruba_speaker_is_a_valid_session_speaker():
    for grew_up in ENUMS["grew_up_hearing"]:
        SpeakerInfo(background="native", grew_up_hearing=grew_up, reading="tone_marks", script="latin")


def test_the_mandarin_values_are_still_valid():
    SpeakerInfo(background="heritage", grew_up_hearing="taiwan", reading="hanzi+pinyin", script="traditional")
