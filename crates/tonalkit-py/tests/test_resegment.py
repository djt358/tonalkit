"""`resegment`: an analysis's nuclei and boundaries found again under other nucleus settings,
from its stored tracks (R154), so the harness can tune them over cached analyses."""

from __future__ import annotations

import json

import pytest
import tonalkit_py

from support import RATE


@pytest.fixture(scope="module")
def analysis_json(pcm) -> str:
    return tonalkit_py.analyze(pcm, RATE)


def test_the_default_settings_give_back_the_same_analysis(analysis_json):
    assert json.loads(tonalkit_py.resegment(analysis_json, 2.0, 6)) == json.loads(analysis_json)


def test_other_settings_change_only_nuclei_boundaries_and_a_cold_register(analysis_json):
    before = json.loads(analysis_json)
    after = json.loads(tonalkit_py.resegment(analysis_json, 20.0, 40))
    for key in before:
        if key not in ("nuclei", "boundaries", "register"):
            assert after[key] == before[key], key
    assert len(after["nuclei"]) <= len(before["nuclei"])


@pytest.mark.parametrize(("dip", "gap"), [(-1.0, 6), (50.0, 6), (float("nan"), 6), (2.0, 0), (2.0, 500)])
def test_settings_out_of_range_raise_value_error(analysis_json, dip, gap):
    with pytest.raises(ValueError, match="dip_db|min_nucleus_gap"):
        tonalkit_py.resegment(analysis_json, dip, gap)


def test_json_that_does_not_parse_raises_value_error():
    with pytest.raises(ValueError, match="analysis_json"):
        tonalkit_py.resegment("{", 2.0, 6)


def test_a_negative_gap_is_a_type_or_overflow_error(analysis_json):
    with pytest.raises((OverflowError, TypeError, ValueError)):
        tonalkit_py.resegment(analysis_json, 2.0, -1)
