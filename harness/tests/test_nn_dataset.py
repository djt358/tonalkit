"""The syllable export (`tonalkit.nn-export.v1`, R141): what `tkh nn export` writes and what
`tkh nn train` and `tkh nn eval` read. Every row carries its speaker, split, source, synthetic
flag and transform, so a run's data mix is exact and any gain can be traced to its data."""

from __future__ import annotations

import json

import numpy as np
import pytest
from nn_support import meta, syllables

from tonekit_harness.nn import dataset
from tonekit_harness.nn import features as F
from tonekit_harness.nn.features import CHANNELS, FRAMES, SCALARS, TARGET, TARGET_MASK


def rows(n: int, **over) -> dataset.SyllableSet:
    rng = np.random.default_rng(n)
    features = rng.normal(0, 1, (n, CHANNELS, FRAMES)).astype(np.float32)
    features[:, TARGET, :] = TARGET_MASK
    cols = {
        "features": features,
        "scalars": rng.normal(0, 1, (n, SCALARS)).astype(np.float32),
        "label": (np.arange(n) % 5).astype(np.int16),
        "template": ((np.arange(n) + 1) % 6 - 1).astype(np.int16),  # -1: not heard
        "speaker": np.array([f"c/s{i % 3}" for i in range(n)]),
        "split": np.array([("calib", "dev", "heldout")[i % 3] for i in range(n)]),
        "clip": np.array([f"c/u{i // 2}" for i in range(n)]),
        "syllable": (np.arange(n) % 2).astype(np.int16),
        "source": np.array(["aishell3"] * n),
        "synthetic": np.zeros(n, bool),
        "transform": np.array([""] * n),
    }
    cols.update(over)
    meta = dataset.ExportMeta(
        tones=("1", "2", "3", "4", "5"), lect="cmn", pack="packs/cmn/cmn.toml", pack_sha256="a" * 64,
        calib_sha256=None, tonalkit_py="test", register_from="speaker", selection="--select c",
        clips=n // 2, skipped_empty=0,
    )  # fmt: skip
    return dataset.SyllableSet(meta=meta, **cols)


def test_a_set_round_trips_exactly(tmp_path):
    s = rows(12)
    dataset.save(s, tmp_path / "export")
    back = dataset.load(tmp_path / "export")
    assert back.meta == s.meta
    for name in dataset.COLUMNS:
        got, want = getattr(back, name), getattr(s, name)
        assert got.dtype.kind == want.dtype.kind, name
        np.testing.assert_array_equal(got, want, err_msg=name)


def test_the_export_says_what_it_is(tmp_path):
    dataset.save(rows(6), tmp_path / "e")
    meta = json.loads((tmp_path / "e" / dataset.META).read_text())
    assert meta["schema"] == "tonalkit.nn-export.v1"
    assert meta["features"] == "tone-features-v1"
    assert (meta["channels"], meta["frames"], meta["scalars"]) == (5, 96, 10)
    assert meta["rows"] == 6


def test_load_never_unpickles(tmp_path):
    dataset.save(rows(4), tmp_path / "e")
    np.save(tmp_path / "e" / "speaker.npy", np.array([{"x": 1}] * 4, dtype=object), allow_pickle=True)
    with pytest.raises(dataset.ExportError, match="speaker"):
        dataset.load(tmp_path / "e")


def test_saving_replaces_an_old_export_whole(tmp_path):
    dataset.save(rows(10), tmp_path / "e")
    (tmp_path / "e" / "stale.npy").write_bytes(b"x")
    dataset.save(rows(4), tmp_path / "e")
    assert dataset.load(tmp_path / "e").meta.clips == 2
    assert not (tmp_path / "e" / "stale.npy").exists()


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"label": np.full(6, 5, np.int16)}, "label"),
        ({"label": np.full(6, -1, np.int16)}, "label"),
        ({"template": np.full(6, 9, np.int16)}, "template"),
        ({"split": np.array(["calib", "dev", "x", "calib", "dev", "gate"])}, "split"),
        ({"synthetic": np.array([True, False, False, False, False, False])}, "transform"),
        ({"transform": np.array(["swap", "", "", "", "", ""])}, "transform"),
        ({"speaker": np.array(["a"] * 5)}, "rows"),
        ({"features": np.zeros((6, CHANNELS, FRAMES), np.float32)}, "target"),
        ({"scalars": np.full((6, SCALARS), np.nan, np.float32)}, "finite"),
    ],
)
def test_an_inconsistent_set_is_refused(over, needle):
    with pytest.raises(dataset.ExportError, match=needle):
        rows(6, **over)


def test_the_gate_split_is_a_valid_split_for_evaluation_only():
    s = rows(3, split=np.array(["gate", "gate", "calib"]))
    assert list(s.split) == ["gate", "gate", "calib"]


def test_a_missing_or_foreign_export_is_an_error(tmp_path):
    with pytest.raises(dataset.ExportError, match="no export"):
        dataset.load(tmp_path / "nothing")
    dataset.save(rows(4), tmp_path / "e")
    meta = json.loads((tmp_path / "e" / dataset.META).read_text())
    meta["features"] = "tone-features-v0"
    (tmp_path / "e" / dataset.META).write_text(json.dumps(meta))
    with pytest.raises(dataset.ExportError, match="tone-features-v0"):
        dataset.load(tmp_path / "e")


def test_select_keeps_rows_and_meta():
    s = rows(9)
    sub = s.select(s.split == "dev")
    assert len(sub) == 3 and set(sub.split) == {"dev"}
    assert sub.meta == s.meta


def test_mix_counts_rows_speakers_and_clips_by_source_and_transform():
    synth = np.array([False, False, True, True, False, True])
    s = rows(
        6,
        synthetic=synth,
        transform=np.array(["", "", "swap-2-3", "swap-2-3", "", "glide"]),
        source=np.array(["aishell3", "aishell3", "synthetic-world", "synthetic-world", "thchs30", "synthetic-world"]),
    )
    mix = dataset.mix(s)
    assert mix["rows"] == 6
    assert mix["real_rows"] == 3 and mix["synthetic_rows"] == 3
    assert mix["by_source"] == {"aishell3": 2, "synthetic-world": 3, "thchs30": 1}
    assert mix["by_transform"] == {"glide": 1, "swap-2-3": 2}
    assert mix["speakers"] == 3 and mix["clips"] == 3
    assert mix["by_label"] == {"1": 2, "2": 1, "3": 1, "4": 1, "5": 1}
    assert len(mix["rows_sha256"]) == 64
    assert dataset.mix(s)["rows_sha256"] == mix["rows_sha256"], "deterministic"
    other = s.select(np.array([True] * 5 + [False]))
    assert dataset.mix(other)["rows_sha256"] != mix["rows_sha256"]


# ---- feature sets (R150) ------------------------------------------------------------------------


def test_a_wide_export_round_trips_and_says_its_set(tmp_path):
    s = syllables(12, features=F.FULL)
    dataset.save(s, tmp_path / "e")
    doc = json.loads((tmp_path / "e" / dataset.META).read_text())
    assert (doc["features"], doc["channels"], doc["frames"]) == (F.FULL.id, 7, 160)
    back = dataset.load(tmp_path / "e")
    assert back.meta == s.meta and back.meta.feature_set == F.FULL
    np.testing.assert_array_equal(back.features, s.features)


def test_narrowing_an_export_slices_every_row_and_relabels_its_set():
    s = syllables(10, features=F.FULL)
    for want in (F.V1, F.SPECTRAL, F.CONTEXT2):
        n = s.narrow(want)
        assert n.meta.features == want.id and n.features.shape[1:] == (want.channels, want.frames)
        np.testing.assert_array_equal(n.features, F.narrow(s.features, F.FULL, want))
        for c in dataset.COLUMNS:
            if c != "features":
                np.testing.assert_array_equal(getattr(n, c), getattr(s, c))
        assert n.meta.pack_sha256 == s.meta.pack_sha256
    assert s.narrow(F.FULL) is s


def test_narrowing_to_a_set_the_export_lacks_is_an_error():
    with pytest.raises(dataset.ExportError, match="export again with a wider --features"):
        syllables(5).narrow(F.SPECTRAL)
    with pytest.raises(dataset.ExportError, match="does not contain"):
        syllables(5, features=F.SPECTRAL).narrow(F.CONTEXT2)


def test_rows_that_do_not_match_their_declared_set_are_refused():
    s = syllables(4, features=F.FULL)
    cols = {c: getattr(s, c) for c in dataset.COLUMNS}
    with pytest.raises(dataset.ExportError, match="not tone-features-v1"):
        dataset.SyllableSet(meta(), **cols)
    with pytest.raises(dataset.ExportError, match="unknown feature set"):
        dataset.SyllableSet(meta(features="tone-features-v9"), **cols)
    # The target channel must be the set's own mask (the middle of five blocks), not v1's position.
    bad = s.features.copy()
    bad[:, F.TARGET, :] = 0
    bad[:, F.TARGET, 32:64] = 1
    with pytest.raises(dataset.ExportError, match="target"):
        dataset.SyllableSet(s.meta, **{**cols, "features": bad})


def test_an_export_written_before_feature_sets_still_loads_as_v1(tmp_path):
    dataset.save(syllables(4), tmp_path / "e")
    doc = json.loads((tmp_path / "e" / dataset.META).read_text())
    assert doc["features"] == "tone-features-v1"
    assert dataset.load(tmp_path / "e").meta.features == "tone-features-v1"


# ---- spans (R152) ------------------------------------------------------------------------------


def test_a_set_without_spans_records_them_as_unknown():
    s = rows(4)
    assert s.span.shape == (4, 2) and s.span.dtype == np.int32
    assert (s.span == dataset.NO_SPAN).all()
    assert s.meta.spans == "engine" and s.meta.unaligned == {}


def test_spans_round_trip_and_follow_select(tmp_path):
    span = np.array([[0, 10], [10, 25], [30, 31], [31, 60]], np.int32)
    s = rows(4, span=span)
    dataset.save(s, tmp_path / "e")
    back = dataset.load(tmp_path / "e")
    np.testing.assert_array_equal(back.span, span)
    np.testing.assert_array_equal(back.select(np.array([2, 0])).span, span[[2, 0]])


def test_an_export_written_before_spans_loads_with_unknown_spans(tmp_path):
    dataset.save(rows(4), tmp_path / "e")
    (tmp_path / "e" / "span.npy").unlink()
    doc = json.loads((tmp_path / "e" / dataset.META).read_text())
    for k in ("spans", "unaligned"):
        doc.pop(k)
    (tmp_path / "e" / dataset.META).write_text(json.dumps(doc))
    back = dataset.load(tmp_path / "e")
    assert (back.span == dataset.NO_SPAN).all() and back.meta.spans == "engine"


@pytest.mark.parametrize(
    ("span", "needle"),
    [
        (np.zeros((3, 2), np.int32), "rows"),
        (np.zeros((4, 3), np.int32), "span"),
        (np.array([[5, 4], [0, 1], [0, 1], [0, 1]], np.int32), "span"),
        (np.array([[-1, 4], [0, 1], [0, 1], [0, 1]], np.int32), "span"),
    ],
)
def test_malformed_spans_are_refused(span, needle):
    with pytest.raises(dataset.ExportError, match=needle):
        rows(4, span=span)


def test_the_meta_records_aligned_spans_and_refusals(tmp_path):
    s = rows(4)
    from dataclasses import replace

    s = dataset.SyllableSet(replace(s.meta, spans="textgrid:rime", unaligned={"nuclei": 3}),
                            **{c: getattr(s, c) for c in dataset.COLUMNS})  # fmt: skip
    dataset.save(s, tmp_path / "e")
    back = dataset.load(tmp_path / "e")
    assert back.meta.spans == "textgrid:rime" and back.meta.unaligned == {"nuclei": 3}
