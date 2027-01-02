"""Segmentation settings (R154): a nucleus dip and gap applied to a cached analysis, and decode
settings applied to the calibration, read from one file."""

from __future__ import annotations

import json

import pytest
import tonalkit_py

from tonekit_harness import segmentation as seg
from tonekit_harness.repo import repo_root
from tonekit_harness.segmentation import Segmentation, SegmentationError

CALIB = (repo_root() / "packs" / "cmn" / "cmn.calib.json").read_text(encoding="utf-8")


def test_the_default_changes_nothing_and_says_engine():
    s = Segmentation()
    assert s.is_default and not s.resegments and s.label() == "engine"
    assert s.calib(CALIB) == CALIB and s.calib(None) is None
    assert s.analysis("{not json}") == "{not json}"  # never even parsed


def test_decode_settings_change_only_their_keys():
    s = Segmentation(decode={"default_rate_s": 0.18, "dur_sigma": 0.6})
    out = json.loads(s.calib(CALIB))
    base = json.loads(CALIB)
    assert out["decode"] == {**base["decode"], "default_rate_s": 0.18, "dur_sigma": 0.6}
    assert {k: v for k, v in out.items() if k != "decode"} == {k: v for k, v in base.items() if k != "decode"}
    assert s.label() == "engine:dip 2, gap 6, default_rate_s 0.18, dur_sigma 0.6"


def test_decode_settings_need_a_calibration():
    with pytest.raises(SegmentationError, match="--calib"):
        Segmentation(decode={"dur_sigma": 0.6}).calib(None)
    with pytest.raises(SegmentationError, match="no decode section"):
        Segmentation(decode={"dur_sigma": 0.6}).calib("{}")


@pytest.mark.parametrize(
    ("kwargs", "needle"),
    [
        ({"dip_db": -1.0}, "dip_db"), ({"dip_db": float("nan")}, "dip_db"), ({"dip_db": 41.0}, "dip_db"),
        ({"min_nucleus_gap": 0}, "min_nucleus_gap"), ({"min_nucleus_gap": 6.5}, "min_nucleus_gap"),
        ({"decode": {"null_bias": 1.0}}, "unknown decode key"), ({"decode": {"dur_sigma": 0.0}}, "dur_sigma"),
        ({"decode": {"insertion_llr": 1.0}}, "insertion_llr"), ({"decode": {"default_rate_s": float("inf")}}, "default_rate_s"),
    ],
)  # fmt: skip
def test_settings_out_of_range_are_refused(kwargs, needle):
    with pytest.raises(SegmentationError, match=needle):
        Segmentation(**kwargs)


def test_resegmenting_goes_through_the_rust_function(monkeypatch):
    calls = []
    monkeypatch.setattr(tonalkit_py, "resegment", lambda a, d, g: calls.append((a, d, g)) or "out")
    assert Segmentation(dip_db=3.0, min_nucleus_gap=8).analysis("in") == "out"
    assert calls == [("in", 3.0, 8)]


def test_a_file_round_trips(tmp_path):
    s = Segmentation(dip_db=1.5, min_nucleus_gap=4, decode={"insertion_llr": -1.0})
    seg.save(s, tmp_path / "s.json")
    assert seg.load(tmp_path / "s.json") == s
    doc = json.loads((tmp_path / "s.json").read_text())
    assert doc["schema"] == "tonalkit.segmentation.v1"


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("{", "cannot read"), ("[]", "not a"), ('{"schema": "x"}', "not a"),
        ('{"schema": "tonalkit.segmentation.v1", "speed": 1}', "unknown key"),
        ('{"schema": "tonalkit.segmentation.v1", "dip_db": 99}', "dip_db"),
    ],
)  # fmt: skip
def test_a_bad_file_is_refused_naming_it(tmp_path, text, needle):
    (tmp_path / "s.json").write_text(text)
    with pytest.raises(SegmentationError, match=needle):
        seg.load(tmp_path / "s.json")


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(SegmentationError, match="cannot read"):
        seg.load(tmp_path / "nope.json")
