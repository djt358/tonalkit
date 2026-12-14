"""Which split a new volunteer speaker joins (ruling R134, amending R70): `gate` until the lect's
recorded corpora hold GATE_FIRST gate speakers, then a pinned hash sends about CALIB_PERCENT% to
`calib` and the rest to `gate`."""

from __future__ import annotations

import hashlib

import pytest

from tonekit_harness.contracts.registry import hashed_split
from tonekit_harness.intake.split import CALIB_PERCENT, GATE_FIRST, SALT, split_bucket, volunteer_split

def reference_bucket(speaker_id: str) -> int:
    digest = hashlib.sha256(f"{SALT}{speaker_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def test_the_rule_is_the_one_dj_chose():
    assert GATE_FIRST == 6
    assert CALIB_PERCENT == 40
    assert SALT == "tonalkit.volunteer-split.v1/"


@pytest.mark.parametrize("gate_speakers", [0, 1, 5])
def test_every_speaker_goes_to_the_gate_until_it_has_six(gate_speakers):
    ids = [f"v-{c * 6}" for c in "abcdefghjkmnpqrstuvwxyz"]
    assert {volunteer_split(i, gate_speakers) for i in ids} == {"gate"}


def test_from_six_gate_speakers_the_bucket_decides():
    ids = [f"v-{a}{b}{c}aaa" for a in "abcdefgh" for b in "jkmnp" for c in "qrstu"]
    for i in ids:
        want = "calib" if reference_bucket(i) < CALIB_PERCENT else "gate"
        assert volunteer_split(i, GATE_FIRST) == want
        assert volunteer_split(i, 1000) == want


def test_the_bucket_is_the_salted_sha256_and_never_the_public_hash():
    ids = [f"v-{a}{b}aaaa" for a in "abcdefghjk" for b in "mnpqrstuvw"]
    assert all(split_bucket(i) == reference_bucket(i) for i in ids)
    # independent of R69's hash, so the volunteer split is its own pinned rule
    public = [int.from_bytes(hashlib.sha256(i.encode()).digest()[:8], "big") % 100 for i in ids]
    assert [split_bucket(i) for i in ids] != public


def test_golden_buckets_are_pinned():
    assert split_bucket("v-k7q2md") == 96
    assert split_bucket("v-aaaaaa") == 34
    assert split_bucket("v-zzzzzz") == 43


def test_buckets_at_the_edge_land_on_the_right_side():
    below = next(i for i in (f"v-{n:06d}" for n in range(10_000)) if split_bucket(i) == CALIB_PERCENT - 1)
    at = next(i for i in (f"v-{n:06d}" for n in range(10_000)) if split_bucket(i) == CALIB_PERCENT)
    assert volunteer_split(below, GATE_FIRST) == "calib"
    assert volunteer_split(at, GATE_FIRST) == "gate"


def test_the_share_is_about_forty_percent_over_many_speakers():
    ids = [f"v-{n:06d}" for n in range(20_000)]
    calib = sum(volunteer_split(i, GATE_FIRST) == "calib" for i in ids) / len(ids)
    assert 0.38 < calib < 0.42


def test_same_input_same_split_every_time():
    assert len({volunteer_split("v-k7q2md", 9) for _ in range(50)}) == 1


@pytest.mark.parametrize("bad", [-1, -100])
def test_a_negative_count_is_refused(bad):
    with pytest.raises(ValueError, match="gate speakers"):
        volunteer_split("v-k7q2md", bad)


def test_public_corpora_keep_their_own_hash():
    assert hashed_split("v-k7q2md") in {"calib", "dev", "heldout"}
