"""The direct span test (R152): `tkh nn export --spans-from` cuts syllables at an aligner's
TextGrids, `tkh nn align-prep` writes the aligner's corpus, and `tkh nn spans` scores models
trained on each segmentation on the same rows."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from adapt_support import aishell3_download
from nn_support import concat, syllables
from scipy.io import wavfile
from test_nn_aligned import textgrid_long

from tonekit_harness import cli
from tonekit_harness.manifest import load as load_manifest
from tonekit_harness.nn import aligned, dataset, net, spans, train
from tonekit_harness.repo import repo_root

PACK = repo_root() / "packs" / "cmn" / "cmn.toml"
SMALL = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))
FAST = train.TrainOptions(epochs=8, batch=32, lr=1e-2, seed=0, shape=SMALL)


def with_spans(s: dataset.SyllableSet, per_clip: int, shift: int = 0) -> dataset.SyllableSet:
    """`s` in clips of `per_clip` syllables, each syllable 20 frames, its onset moved `shift`."""
    n = len(s)
    syllable = (np.arange(n) % per_clip).astype(np.int16)
    start = syllable.astype(np.int32) * 20 + shift
    span = np.stack([np.maximum(start, 0), start + 20], axis=1).astype(np.int32)
    clip = np.array([f"c/{s.meta.clips}-{i // per_clip}" for i in range(n)])
    return replace(s, clip=clip, syllable=syllable, span=span)


@pytest.fixture(scope="module")
def pair():
    """The same rows twice: engine spans give a noisy pitch, the aligner's a clean one."""
    def build(noise: float, shift: int, spans_label: str) -> dataset.SyllableSet:
        s = concat(syllables(300, seed=1, split="calib", noise=noise), syllables(200, seed=3, split="heldout", noise=noise))
        s = with_spans(s, 10, shift)
        return replace(s, meta=replace(s.meta, spans=spans_label, unaligned={} if spans_label == "engine" else {"nuclei": 2}))
    return build(1.6, 0, "engine"), build(0.2, 6, "textgrid:rime")


@pytest.fixture(scope="module")
def models(pair, tmp_path_factory):
    out = {}
    for name, s in zip(("engine", "aligned"), pair, strict=True):
        where = tmp_path_factory.mktemp(name) / name
        train.write(where, train.train(s, FAST), s.meta, FAST)
        out[name] = str(where)
    return out


# ---- common rows -------------------------------------------------------------------------------


def test_common_rows_are_the_splits_rows_in_both_in_the_engines_order(pair):
    engine, al = pair
    dropped = al.select(np.flatnonzero(~((al.split == "heldout") & (al.syllable == 3))))
    e, a = spans.common_rows(engine, dropped, "heldout")
    assert len(e) == len(a) == int(((engine.split == "heldout") & (engine.syllable != 3)).sum())
    assert e.clip.tolist() == a.clip.tolist() and e.syllable.tolist() == a.syllable.tolist()
    reordered = dropped.select(np.arange(len(dropped))[::-1])
    e2, a2 = spans.common_rows(engine, reordered, "heldout")
    assert a2.clip.tolist() == e.clip.tolist() and a2.syllable.tolist() == e.syllable.tolist()


def test_synthetic_rows_are_in_neither_count(pair):
    engine, al = pair
    flagged = replace(al, synthetic=al.syllable == 0, transform=np.where(al.syllable == 0, "swap", ""))
    e, _ = spans.common_rows(engine, flagged, "heldout")
    assert (e.syllable != 0).all()


@pytest.mark.parametrize(
    ("change", "needle"),
    [
        (lambda s: replace(s, label=(s.label + 1) % 5), "label"),
        (lambda s: replace(s, speaker=np.char.add(s.speaker.astype(str), "x")), "speaker"),
        (lambda s: replace(s, clip=np.char.add(s.clip.astype(str), "x")), "share no"),
        (lambda s: replace(s, meta=replace(s.meta, tones=("a", "b", "c", "d", "e"))), "tones"),
    ],
)
def test_exports_that_disagree_are_refused(pair, change, needle):
    engine, al = pair
    with pytest.raises(dataset.ExportError, match=needle):
        spans.common_rows(engine, change(al), "heldout")


# ---- boundaries --------------------------------------------------------------------------------


def test_boundary_distances_are_in_ms_and_by_index():
    e = np.array([[0, 20], [20, 40], [40, 60], [100, 120]], np.int32)
    a = np.array([[0, 20], [26, 40], [40, 70], [100, 110]], np.int32)
    idx = np.array([0, 1, 2, 11], np.int16)
    b = spans.boundaries(e, a, idx)
    assert b.rows == 4
    assert b.onset_median_ms == 0.0 and b.offset_median_ms == 50.0
    assert b.onset_far == 0.25 and b.offset_far == 0.5  # onsets 0, 60, 0, 0 ms; offsets 0, 0, 100, 100 ms
    assert b.duration_ratio_median == pytest.approx(np.median([1.0, 0.7, 1.5, 0.5]))
    assert [(n, k) for n, k, _, _ in b.by_index] == [("0-2", 3), ("10-14", 1)]
    assert b.by_index[0][2] == pytest.approx(1 / 3) and b.by_index[0][3] == pytest.approx(1 / 3)


def test_rows_without_a_recorded_span_are_left_out_of_the_boundaries():
    unknown = np.full((2, 2), dataset.NO_SPAN, np.int32)
    known = np.array([[0, 10], [10, 20]], np.int32)
    assert spans.boundaries(unknown, known, np.zeros(2, np.int16)) is None
    mixed = np.array([[0, 10], [dataset.NO_SPAN, dataset.NO_SPAN]], np.int32)
    assert spans.boundaries(mixed, known, np.zeros(2, np.int16)).rows == 1


# ---- the comparison ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def result(pair, models):
    return spans.compare(*pair, engine_model=models["engine"], aligned_model=models["aligned"])


def test_the_answer_is_the_aligned_model_on_aligned_spans_against_the_engine_pair(result):
    cells = {(c.model, c.spans): c.accuracy for c in result.cells}
    assert set(cells) == {("engine", "engine"), ("engine", "aligned"), ("aligned", "aligned"), ("aligned", "engine")}
    d, lo, hi = result.headline
    assert d == pytest.approx(cells["aligned", "aligned"] - cells["engine", "engine"])
    assert lo <= d <= hi
    assert d > 0.1 and lo > 0  # the clean pitch is learnable, the noisy one much less


def test_every_cell_is_over_the_same_rows_with_positions(result, pair):
    assert result.rows == int((pair[0].split == "heldout").sum()) == result.engine_rows == result.aligned_rows
    for c in result.cells:
        assert set(c.by_position) == {"only", "first", "middle", "last"}
        assert c.by_position["only"] is None and c.by_position["first"] is not None


def test_the_report_records_provenance_refusals_and_boundaries(result):
    assert result.aligned_spans == "textgrid:rime" and result.unaligned == {"nuclei": 2}
    b = result.boundaries
    assert b.onset_median_ms == 60.0 and b.offset_median_ms == 60.0 and b.onset_far == 1.0
    text = spans.report(result)
    for needle in ("**answer: aligned model on aligned spans", "nuclei 2", "| engine spans | engine spans |",
                   "| aligned spans | aligned spans |", "## Boundaries", "| 0-2 |", "## Reading it"):  # fmt: skip
        assert needle in text, needle


def test_without_an_aligned_model_there_is_no_answer(pair, models):
    r = spans.compare(*pair, engine_model=models["engine"])
    assert r.headline is None and len(r.cells) == 2
    assert "no aligned model given" in spans.report(r)


def test_old_exports_without_spans_say_so(pair, models):
    engine, al = pair
    r = spans.compare(replace(engine, span=None), al, engine_model=models["engine"])
    assert r.boundaries is None and "Not recorded" in spans.report(r)


def test_the_comparison_refuses_calib_and_an_engine_second_export(pair, models):
    engine, al = pair
    with pytest.raises(spans.EvalError, match="calib"):
        spans.compare(engine, al, engine_model=models["engine"], split="calib")
    with pytest.raises(spans.EvalError, match="same spans"):
        spans.compare(engine, engine, engine_model=models["engine"])
    with pytest.raises(spans.EvalError, match="same spans"):
        spans.compare(al, al, engine_model=models["engine"])


def test_a_tuned_engine_export_compares_against_the_default_one(pair, models):
    # R154: the second export may be the engine's own spans under tuned settings.
    engine, al = pair
    tuned = replace(al, meta=replace(al.meta, spans="engine:dip 3, gap 6", unaligned={}))
    r = spans.compare(engine, tuned, engine_model=models["engine"], aligned_model=models["aligned"])
    assert r.aligned_spans == "engine:dip 3, gap 6" and r.headline is not None
    assert "engine:dip 3, gap 6" in spans.report(r)


def test_the_comparison_is_deterministic(pair, models, result):
    assert spans.compare(*pair, engine_model=models["engine"], aligned_model=models["aligned"]) == result


# ---- end to end on a synthetic download --------------------------------------------------------


def grids_from(engine: dataset.SyllableSet, data: Path, out: Path) -> int:
    """A TextGrid per clip whose syllables are exactly the engine's spans: t + a vowel (+ a nasal
    coda where the pinyin has one) filling each span. Syllables the engine left empty get a sliver
    after the previous one."""
    clips = {f"aishell3/{c.id}": c for c in load_manifest(data / "corpora" / "aishell3" / "manifest.jsonl")}
    by_clip: dict[str, dict[int, tuple[int, int]]] = {}
    for c, i, (s, e) in zip(engine.clip.tolist(), engine.syllable.tolist(), engine.span.tolist(), strict=True):
        by_clip.setdefault(c, {})[int(i)] = (s, e)
    written = 0
    for cid, spans_of in by_clip.items():
        clip = clips[cid]
        rate, pcm = wavfile.read(data / "corpora" / "aishell3" / clip.path)
        xmax = len(pcm) / rate
        rows, t = [], 0.0
        for i, base in enumerate(clip.intended.labels):
            s, e = spans_of.get(i, (round(t * 100), round(t * 100)))
            a, b = s / 100, max(e / 100, s / 100 + 0.006)
            coda = aligned.coda_count(base)
            cuts = np.linspace(a, b, 3 + coda)
            rows += [(cuts[0], cuts[1], "t"), (cuts[1], cuts[2], "a˥")]
            if coda:
                rows.append((cuts[2], cuts[3], "n"))
            t = b
        where = out / clip.speaker / f"{clip.id}.TextGrid"
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(textgrid_long({"words": [], "phones": rows}, xmax), encoding="utf-8")
        written += 1
    return written


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    where = tmp_path_factory.mktemp("spans-e2e")
    src = aishell3_download(where / "download")
    data = where / "data"
    assert cli.main(["adapt", "aishell3", str(src), "--data", str(data)]) == 0
    engine = where / "engine"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--out",
                     str(engine), "--register-from", "speaker", "--features", "v1"]) == 0  # fmt: skip
    return src, data, where, dataset.load(engine), engine


def test_the_engine_export_records_each_rows_span(corpus):
    *_, s, _ = corpus
    assert s.meta.spans == "engine" and s.meta.unaligned == {}
    assert (s.span[:, 1] > s.span[:, 0]).all()  # empty spans are never rows


def test_align_prep_writes_links_and_hanzi_one_per_syllable(corpus, capsys):
    src, data, where, s, _ = corpus
    out = where / "mfa-corpus"
    capsys.readouterr()
    assert cli.main(["nn", "align-prep", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--transcripts", str(src), "--out", str(out)]) == 0  # fmt: skip
    clips = load_manifest(data / "corpora" / "aishell3" / "manifest.jsonl")
    assert f"wrote {len(clips)} clips" in capsys.readouterr().out
    for c in clips:
        lab = (out / c.speaker / f"{c.id}.lab").read_text(encoding="utf-8").split()
        assert len(lab) == len(c.intended.tones)
        wav = out / c.speaker / f"{c.id}.wav"
        assert wav.read_bytes() == (data / "corpora" / "aishell3" / c.path).read_bytes()
    assert (out / "SSB0005" / "SSB00050001.lab").read_text(encoding="utf-8") == "你 好\n"
    # running it again replaces, never duplicates
    assert cli.main(["nn", "align-prep", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--transcripts", str(src), "--out", str(out)]) == 0  # fmt: skip


def test_align_prep_counts_a_transcript_that_does_not_fit(corpus, tmp_path, capsys):
    src, data, *_ = corpus
    bent = tmp_path / "bent"
    import shutil

    shutil.copytree(src, bent)
    content = bent / "train" / "content.txt"
    content.write_text(content.read_text(encoding="utf-8").replace("你 ni2 好 hao3", "你 ni2", 1), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["nn", "align-prep", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--transcripts", str(bent), "--out", str(tmp_path / "c")]) == 0  # fmt: skip
    assert "syllable count 1" in capsys.readouterr().out


def test_align_prep_refuses_a_directory_that_is_not_the_download(corpus, tmp_path, capsys):
    _, data, *_ = corpus
    assert cli.main(["nn", "align-prep", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--transcripts", str(tmp_path), "--out", str(tmp_path / "c")]) == 1  # fmt: skip
    assert "spk-info.txt" in capsys.readouterr().err


def test_aligned_spans_equal_to_the_engines_reproduce_the_engine_export(corpus, tmp_path):
    _, data, where, s, _ = corpus
    grids = tmp_path / "grids"
    assert grids_from(s, data, grids) > 0
    out = tmp_path / "aligned"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--out",
                     str(out), "--register-from", "speaker", "--features", "v1", "--spans-from", str(grids),
                     "--span-part", "syllable"]) == 0  # fmt: skip
    a = dataset.load(out)
    assert a.meta.spans == "textgrid:syllable" and a.meta.unaligned == {}
    keep = {(c, int(i)) for c, i in zip(s.clip.tolist(), s.syllable.tolist(), strict=True)}
    rows = [k for k, (c, i) in enumerate(zip(a.clip.tolist(), a.syllable.tolist(), strict=True)) if (c, int(i)) in keep]
    a = a.select(np.array(rows, int))
    assert len(a) == len(s)
    np.testing.assert_array_equal(a.span, s.span)
    np.testing.assert_array_equal(a.features, s.features)
    np.testing.assert_array_equal(a.scalars, s.scalars)
    np.testing.assert_array_equal(a.label, s.label)
    np.testing.assert_array_equal(a.template, s.template)


def test_a_flat_textgrid_directory_is_read_too(corpus, tmp_path):
    _, data, _, s, _ = corpus
    grids = tmp_path / "grids"
    grids_from(s, data, grids)
    flat = tmp_path / "flat"
    flat.mkdir()
    for f in grids.rglob("*.TextGrid"):
        f.rename(flat / f.name)
    out = tmp_path / "aligned"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--out",
                     str(out), "--register-from", "speaker", "--features", "v1", "--spans-from", str(flat)]) == 0  # fmt: skip
    assert dataset.load(out).meta.unaligned == {}


def test_a_missing_or_unsplittable_grid_drops_its_clip_and_counts_why(corpus, tmp_path, capsys):
    _, data, _, s, _ = corpus
    grids = tmp_path / "grids"
    grids_from(s, data, grids)
    files = sorted(grids.rglob("*.TextGrid"))
    assert len(files) >= 2
    files[0].unlink()
    files[1].write_text(textgrid_long({"phones": [(0.0, 0.1, "t")]}, 0.1), encoding="utf-8")
    out = tmp_path / "aligned"
    capsys.readouterr()
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--out",
                     str(out), "--register-from", "speaker", "--features", "v1", "--spans-from", str(grids)]) == 0  # fmt: skip
    a = dataset.load(out)
    assert sum(a.meta.unaligned.values()) == 2 and a.meta.unaligned["no textgrid"] == 1
    assert a.meta.spans == "textgrid:rime"
    assert len(set(a.clip.tolist())) == len(set(s.clip.tolist())) - 2
    assert "clips the aligner's spans refused: no textgrid 1" in capsys.readouterr().out


def test_spans_cli_end_to_end(corpus, tmp_path, capsys):
    _, data, _, s, engine_dir = corpus
    grids = tmp_path / "grids"
    grids_from(s, data, grids)
    out = tmp_path / "aligned"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--out",
                     str(out), "--register-from", "speaker", "--features", "v1", "--spans-from", str(grids)]) == 0  # fmt: skip
    a = dataset.load(out)
    split = next(sp for sp in ("heldout", "dev") if (s.split == sp).any() and (a.split == sp).any())
    opts = replace(FAST, epochs=1)
    models = {}
    for name, x in (("engine", s), ("aligned", a)):
        calib = replace(x, split=np.where(x.split == split, split, "calib"))
        models[name] = tmp_path / f"model-{name}"
        train.write(models[name], train.train(calib, opts), x.meta, opts)
    report = tmp_path / "spans.md"
    capsys.readouterr()
    assert cli.main(["nn", "spans", str(engine_dir), str(out), "--engine-model", str(models["engine"]),
                     "--aligned-model", str(models["aligned"]), "--split", split, "--report", str(report)]) == 0  # fmt: skip
    assert "aligned/aligned against engine/engine" in capsys.readouterr().out
    assert "## Boundaries" in report.read_text()
    assert cli.main(["nn", "spans", str(engine_dir), str(engine_dir), "--engine-model", str(models["engine"]),
                     "--split", split, "--report", str(report)]) == 1  # fmt: skip
    assert "--spans-from" in capsys.readouterr().err


# ---- controls (R153) -------------------------------------------------------------------------


def test_clip_lengths_are_one_more_than_the_highest_index_in_the_clip():
    s = with_spans(syllables(12, seed=9), 5)  # clips of 5, 5 and 2
    assert spans.clip_lengths(s).tolist() == [5] * 10 + [2] * 2


def test_geometry_inputs_read_only_where_and_how_long():
    s = with_spans(syllables(10, seed=9), 5)
    x = spans.geometry_inputs(s)
    assert x.shape == (10, 6)
    np.testing.assert_array_equal(x[:, 3], s.syllable)
    assert x[0, 4] == 0.0 and x[4, 4] == 1.0  # place in the clip
    # the pitch channel never enters
    f = s.features.copy()
    f[:, 0, :] *= 3  # the pitch channel
    louder = replace(s, features=f)
    np.testing.assert_array_equal(spans.geometry_inputs(louder), x)


def test_geometry_alone_finds_a_tone_the_durations_encode_and_no_more():
    s = with_spans(syllables(600, seed=4), 10)
    rng = np.random.default_rng(0)
    leaky = s.scalars.copy()
    leaky[:, 0] = s.label + rng.normal(0, 0.1, len(s))
    blind = s.scalars.copy()
    blind[:, 0] = rng.normal(0, 1, len(s))
    y = np.asarray(s.label, int)
    for scalars, lo, hi in ((leaky, 0.95, 1.0), (blind, 0.0, 0.35)):
        x = spans.geometry_inputs(replace(s, scalars=scalars))
        predict = spans.geometry_classifier(x[:400], y[:400], 5)
        acc = float((predict(x[400:]) == y[400:]).mean())
        assert lo <= acc <= hi, acc
    x = spans.geometry_inputs(replace(s, scalars=leaky))
    a = spans.geometry_classifier(x[:400], y[:400], 5)(x[400:])
    b = spans.geometry_classifier(x[:400], y[:400], 5)(x[400:])
    np.testing.assert_array_equal(a, b)


def test_the_report_has_the_controls(result):
    assert set(result.geometry) == {"engine", "aligned"}
    assert 0.0 <= result.majority <= 1.0
    assert sum(result.length_rows.values()) == result.rows
    for c in result.cells:
        assert set(c.by_length) == set(spans.LENGTH_NAMES)
        assert c.by_length["10-14"] is not None and c.by_length["1-4"] is None  # clips of 10
    text = spans.report(result)
    assert "## By clip length (syllables)" in text and "## Span geometry alone" in text
    assert "| 10-14 (" in text
