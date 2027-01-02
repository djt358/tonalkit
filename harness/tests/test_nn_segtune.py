"""`tkh nn segtune` (R154): score the engine's decoded spans against an aligner's and search the
nucleus and decode settings for the best overlap, on the fit splits only. Synthetic download, no
recording of anyone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from adapt_support import aishell3_download
from test_nn_spans import grids_from

from tonekit_harness import cli
from tonekit_harness import segmentation as seg
from tonekit_harness.nn import dataset, segtune
from tonekit_harness.nn.segtune import Score, score_clip
from tonekit_harness.repo import repo_root

PACK = repo_root() / "packs" / "cmn" / "cmn.toml"
CALIB = repo_root() / "packs" / "cmn" / "cmn.calib.json"
DEFAULTS = {k: float(v) for k, v in json.loads(CALIB.read_text())["decode"].items() if k in seg.DECODE_KEYS}


# ---- scoring one clip --------------------------------------------------------------------------


def test_identical_spans_are_all_same_with_full_overlap_and_zero_edges():
    s = score_clip([(0, 10), (10, 20)], [(0, 10), (10, 20)], nuclei=2)
    assert s.outcomes == {"same": 2, "wrong nucleus": 0, "outside": 0, "empty": 0}
    assert s.mean_iou == 1.0 and s.onset == [0.0, 0.0] and s.offset == [0.0, 0.0] and s.extra_nuclei == 0


def test_each_outcome_is_told_apart():
    target = [(0, 10), (20, 30), (40, 50), (60, 70)]
    engine = [(2, 8), (0, 10), (12, 18), (60, 60)]  # same, on syllable 0's vowel, in a gap, empty
    s = score_clip(engine, target, nuclei=6)
    assert s.outcomes == {"same": 1, "wrong nucleus": 1, "outside": 1, "empty": 1}
    assert s.extra_nuclei == 2
    assert s.onset == [20.0] and s.offset == [-20.0]  # ms, engine minus aligned
    assert s.mean_iou == pytest.approx((0.6 + 0 + 0 + 0) / 4)


def test_a_span_on_the_aligned_edge_belongs_to_the_later_syllable():
    # centre 10 is the end of (0,10) (exclusive) and the start of (10,20)
    s = score_clip([(5, 15), (10, 20)], [(0, 10), (10, 20)], nuclei=2)
    assert s.outcomes["wrong nucleus"] == 1 and s.outcomes["same"] == 1


def test_a_length_mismatch_is_refused():
    with pytest.raises(segtune.SegtuneError, match="2 engine spans for 3"):
        score_clip([(0, 1), (1, 2)], [(0, 1), (1, 2), (2, 3)], nuclei=2)


def test_iou_edge_cases():
    assert segtune.iou((0, 10), (10, 20)) == 0.0
    assert segtune.iou((0, 10), (0, 10)) == 1.0
    assert segtune.iou((0, 0), (0, 10)) == 0.0
    assert segtune.iou((0, 10), (5, 15)) == pytest.approx(5 / 15)


def test_scores_add_up_and_keep_clip_lengths_apart():
    total = Score()
    total.add(score_clip([(0, 10)], [(0, 10)], nuclei=1))
    total.add(score_clip([(0, 10)] * 12, [(i * 10, i * 10 + 10) for i in range(12)], nuclei=12))
    assert total.syllables == 13 and total.outcomes["same"] == 2
    assert total.by_length["1-4"] == (1, 1.0, 1) and total.by_length["10-14"][0] == 12


@pytest.mark.parametrize(("n", "name"), [(1, "1-4"), (4, "1-4"), (5, "5-9"), (9, "5-9"), (10, "10-14"), (15, "15+"), (40, "15+")])
def test_clip_length_bins_match_the_span_reports(n, name):
    assert segtune.length_name(n) == name


# ---- search ------------------------------------------------------------------------------------


def fake_score(peak: dict[str, float]):
    """A score peaking at `peak`, separable per knob, counting calls."""
    calls = []

    def score(s: seg.Segmentation) -> Score:
        calls.append(s)
        loss = sum(abs(segtune.knob_value(s, k, DEFAULTS) - v) for k, v in peak.items())
        out = Score(syllables=1)
        out.iou = 1.0 / (1.0 + loss)
        out.outcomes["same"] = 1
        return out

    return score, calls


def test_the_search_finds_a_separable_peak_on_the_grid():
    score, calls = fake_score({"dip_db": 3.0, "min_nucleus_gap": 8, "dur_sigma": 0.6})
    best, s, steps = segtune.search(score, DEFAULTS)
    assert (best.dip_db, best.min_nucleus_gap, best.decode) == (3.0, 8, {"dur_sigma": 0.6})
    assert s.mean_iou == 1.0
    keys = [(c.dip_db, c.min_nucleus_gap, tuple(sorted(c.decode.items()))) for c in calls]
    assert len(keys) == len(set(keys))  # no setting scored twice
    assert any(t.kept for t in steps)


def test_when_nothing_beats_the_defaults_the_defaults_are_kept():
    score, _ = fake_score({"dip_db": 2.0, "min_nucleus_gap": 6})
    best, _, steps = segtune.search(score, DEFAULTS)
    assert best == seg.Segmentation() and best.is_default and not any(t.kept for t in steps)


def test_a_decode_value_equal_to_the_calibrations_is_not_recorded():
    changed = segtune.canonical(seg.Segmentation(decode={"dur_sigma": DEFAULTS["dur_sigma"], "insertion_llr": -1.0}), DEFAULTS)
    assert changed.decode == {"insertion_llr": -1.0}


def test_every_grid_holds_the_engines_default():
    assert seg.DEFAULT_DIP_DB in segtune.GRID["dip_db"] and seg.DEFAULT_GAP in segtune.GRID["min_nucleus_gap"]
    for k in ("default_rate_s", "dur_sigma", "filler_per_frame", "insertion_llr"):
        assert DEFAULTS[k] in segtune.GRID[k], k
        for v in segtune.GRID[k]:
            seg.Segmentation(decode={k: v})  # every grid value is a legal setting


def test_the_search_is_deterministic():
    a = segtune.search(fake_score({"dip_db": 4.0, "insertion_llr": -1.0})[0], DEFAULTS)
    b = segtune.search(fake_score({"dip_db": 4.0, "insertion_llr": -1.0})[0], DEFAULTS)
    assert a[0] == b[0] and [(t.knob, t.value) for t in a[2]] == [(t.knob, t.value) for t in b[2]]


# ---- sampling ----------------------------------------------------------------------------------


class _C:
    def __init__(self, i):
        self.id = i


def test_the_sample_is_fixed_by_seed_and_in_id_order():
    clips = [_C(f"c/{i:03d}") for i in range(50)]
    a, b = segtune.sample(clips, 10, 0), segtune.sample(list(reversed(clips)), 10, 0)
    assert [c.id for c in a] == [c.id for c in b] == sorted(c.id for c in a) and len(a) == 10
    assert [c.id for c in segtune.sample(clips, 10, 1)] != [c.id for c in a]
    assert len(segtune.sample(clips, None, 0)) == 50 and len(segtune.sample(clips, 99, 0)) == 50


# ---- end to end --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    where = tmp_path_factory.mktemp("segtune")
    data = where / "data"
    assert cli.main(["adapt", "aishell3", str(aishell3_download(where / "download")), "--data", str(data)]) == 0
    engine = where / "engine"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--out", str(engine), "--register-from", "speaker", "--features", "v1"]) == 0  # fmt: skip
    grids = where / "grids"
    assert grids_from(dataset.load(engine), data, grids) > 0
    return data, grids


def tune(data: Path, grids: Path, out: Path, *extra: str, select=("aishell3:calib",)) -> int:
    sel = [x for s in select for x in ("--select", s)]
    return cli.main(["nn", "segtune", "--data", str(data), *sel, "--pack", str(PACK), "--calib", str(CALIB),
                     "--textgrids", str(grids), "--span-part", "syllable", "--out", str(out), *extra])  # fmt: skip


def test_against_the_engines_own_spans_the_defaults_win(corpus, tmp_path, capsys):
    data, grids = corpus
    assert tune(data, grids, tmp_path / "t") == 0
    best = seg.load(tmp_path / "t" / "segmentation.json")
    text = (tmp_path / "t" / "segtune.md").read_text(encoding="utf-8")
    assert "## Search" in text and "| default: engine |" in text and "wrong nucleus" in text
    # Grids cut on the default decode's own spans: nothing beats the defaults' non-empty syllables.
    out = capsys.readouterr().out
    assert "overlap" in out
    assert best.is_default, best.label()


def test_the_search_refuses_heldout(corpus, tmp_path, capsys):
    data, grids = corpus
    assert tune(data, grids, tmp_path / "t", select=("aishell3",)) == 1
    assert "--params" in capsys.readouterr().err


def test_given_settings_score_heldout_once_without_a_search(corpus, tmp_path, capsys):
    data, grids = corpus
    seg.save(seg.Segmentation(dip_db=30.0, min_nucleus_gap=60), tmp_path / "s.json")
    assert tune(data, grids, tmp_path / "t", "--params", str(tmp_path / "s.json"), select=("aishell3:heldout",)) == 0
    text = (tmp_path / "t" / "segtune.md").read_text(encoding="utf-8")
    assert "## Search" not in text and "| given: engine:dip 30, gap 60 |" in text
    assert not (tmp_path / "t" / "segmentation.json").exists()


def test_a_run_is_deterministic(corpus, tmp_path):
    data, grids = corpus
    assert tune(data, grids, tmp_path / "a", "--clips", "3") == 0
    assert tune(data, grids, tmp_path / "b", "--clips", "3", "--jobs", "3") == 0
    assert (tmp_path / "a" / "segtune.md").read_text() == (tmp_path / "b" / "segtune.md").read_text()


def test_grids_that_are_missing_fail_cleanly(corpus, tmp_path, capsys):
    data, _ = corpus
    assert tune(data, tmp_path / "none", tmp_path / "t") == 1
    assert "no clip had aligned spans" in capsys.readouterr().err


def test_a_negative_clip_count_is_refused(corpus, tmp_path, capsys):
    data, grids = corpus
    assert tune(data, grids, tmp_path / "t", "--clips", "-1") == 1
    assert "--clips" in capsys.readouterr().err
