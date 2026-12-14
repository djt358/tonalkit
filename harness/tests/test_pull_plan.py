"""What `tkh pull` does with each object in the bucket (R135). Pure: no files, no network."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tonekit_harness.pull.plan import Step, inbox_name, parse_key, plan
from tonekit_harness.pull.r2 import Listed

MD5 = "0" * 32
OTHER = "f" * 32
PURGED_AT = datetime(2026, 12, 1, tzinfo=UTC)


def obj(key, etag=MD5, size=10):
    return Listed(key, etag, size)


def one(objects, **state):
    kw = {"in_corpus": {}, "purged": {}, "inbox": {}} | state
    return plan(objects, **kw)


@pytest.mark.parametrize(
    ("key", "want"),
    [
        ("quarantine/s05-v1/K7Q2MD.zip", ("quarantine", "s05-v1", "K7Q2MD")),
        ("inbox/s05-v1/ABC234.zip", ("inbox", "s05-v1", "ABC234")),
    ],
)
def test_a_kit_bundle_key_parses(key, want):
    assert parse_key(key) == want


@pytest.mark.parametrize(
    "key",
    [
        "quarantine/s05-v1/k7q2md.zip",  # lower case is not a code
        "quarantine/s05-v1/K7Q2M0.zip",  # 0 is not in the alphabet
        "quarantine/s05-v1/K7Q2MDX.zip",
        "quarantine/S05/K7Q2MD.zip",  # deck ids are lower case
        "quarantine/../K7Q2MD.zip",
        "quarantine/s05-v1/sub/K7Q2MD.zip",
        "quarantine/s05-v1/K7Q2MD.zip.exe",
        "other/s05-v1/K7Q2MD.zip",
        "quarantine/s05-v1/K7Q2MD.ZIP",
        "/quarantine/s05-v1/K7Q2MD.zip",
        "",
    ],
)
def test_anything_else_is_not_a_bundle_key(key):
    assert parse_key(key) is None


def test_the_local_name_is_the_kits_own_so_purge_finds_it():
    assert inbox_name("s05-v1", "K7Q2MD") == "tonalkit-s05-v1-K7Q2MD.zip"


def test_a_new_bundle_is_fetched():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")])
    assert (s.action, s.code, s.deck, s.local) == ("fetch", "K7Q2MD", "s05-v1", "tonalkit-s05-v1-K7Q2MD.zip")


def test_one_already_in_the_inbox_with_the_same_bytes_is_left():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")], inbox={"tonalkit-s05-v1-K7Q2MD.zip": MD5})
    assert s.action == "pulled"


def test_one_in_the_inbox_that_changed_in_the_bucket_is_fetched_again():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")], inbox={"tonalkit-s05-v1-K7Q2MD.zip": OTHER})
    assert s.action == "refetch"


def test_one_already_taken_in_is_left_and_says_where():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")], in_corpus={"K7Q2MD": ["volunteers-s05-v1"]})
    assert s.action == "taken_in" and "volunteers-s05-v1" in s.note


def test_a_purged_session_is_never_fetched_and_the_bucket_copy_is_named():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")], purged={"K7Q2MD": PURGED_AT})
    assert s.action == "purged" and "2026-12-01" in s.note and "quarantine/s05-v1/K7Q2MD.zip" in s.note


def test_purged_wins_over_taken_in_and_inbox():
    (s,) = one(
        [obj("quarantine/s05-v1/K7Q2MD.zip")],
        purged={"K7Q2MD": PURGED_AT},
        in_corpus={"K7Q2MD": ["c"]},
        inbox={"tonalkit-s05-v1-K7Q2MD.zip": MD5},
    )
    assert s.action == "purged"


def test_a_session_under_both_prefixes_uses_quarantine():
    """inbox/ holds uploads from before the exact-bundle checks (PR 33); quarantine/ passed them."""
    steps = one([obj("inbox/s05-v1/K7Q2MD.zip", OTHER), obj("quarantine/s05-v1/K7Q2MD.zip")])
    assert [(s.key, s.action) for s in steps] == [
        ("inbox/s05-v1/K7Q2MD.zip", "duplicate"),
        ("quarantine/s05-v1/K7Q2MD.zip", "fetch"),
    ]


def test_the_same_code_under_two_decks_fetches_neither():
    """Codes are random: two decks with one code is a collision or tampering, for a person to look at."""
    steps = one([obj("quarantine/s05-v1/K7Q2MD.zip"), obj("quarantine/s06-v1/K7Q2MD.zip")])
    assert {s.action for s in steps} == {"conflict"}


def test_an_unexpected_key_is_left_alone():
    (s,) = one([obj("quarantine/notes.txt")])
    assert s.action == "unexpected" and s.code is None


def test_an_object_over_the_cap_is_not_fetched():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip", size=41 * 1024 * 1024)])
    assert s.action == "too_large"


def test_steps_come_sorted_by_key_whatever_the_listing_order():
    keys = ["quarantine/s05-v1/ZZZ234.zip", "quarantine/s05-v1/AAA234.zip", "inbox/s05-v1/MMM234.zip"]
    a = [s.key for s in one([obj(k) for k in keys])]
    b = [s.key for s in one([obj(k) for k in reversed(keys)])]
    assert a == b == sorted(keys)


def test_a_step_is_a_plain_value():
    (s,) = one([obj("quarantine/s05-v1/K7Q2MD.zip")])
    assert isinstance(s, Step) and s == one([obj("quarantine/s05-v1/K7Q2MD.zip")])[0]
