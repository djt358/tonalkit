"""`tkh nn export` (R141): one row per measured syllable of a selection, with tonalkit's own
features (`tonalkit_py.nn_inputs` on the decoded spans), the tone the transcript says was spoken,
the fitted templates' argmax answer on the same syllable, and its speaker's split and source.
Run on a tiny synthetic download in AISHELL-3's layout (adapt_support.py): no recording of anyone."""

from __future__ import annotations

import json

import numpy as np
import pytest
from adapt_support import aishell3_download

from tonekit_harness import cli
from tonekit_harness.manifest import load as load_manifest
from tonekit_harness.nn import dataset, export
from tonekit_harness.nn import features as F
from tonekit_harness.nn.features import TARGET
from tonekit_harness.repo import repo_root

PACK = repo_root() / "packs" / "cmn" / "cmn.toml"


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    where = tmp_path_factory.mktemp("nn-export")
    src = aishell3_download(where / "download")
    data = where / "data"
    assert cli.main(["adapt", "aishell3", str(src), "--data", str(data)]) == 0
    return data


@pytest.fixture(scope="module")
def exported(data, tmp_path_factory):
    out = tmp_path_factory.mktemp("out") / "export"
    code = cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--out", str(out), "--register-from", "speaker"])  # fmt: skip
    assert code == 0
    return dataset.load(out), out


def corpus_clips(data):
    return load_manifest(data / "corpora" / "aishell3" / "manifest.jsonl")


def test_every_measured_syllable_is_a_row(data, exported):
    s, _ = exported
    clips = corpus_clips(data)
    syllables = sum(len(c.intended.tones) for c in clips)
    assert len(s) + s.meta.skipped_empty == syllables
    assert s.meta.clips == len(clips)
    assert len(s) > 0


def test_labels_are_the_spoken_tones(data, exported):
    s, _ = exported
    by_clip = {f"aishell3/{c.id}": c.produced_tones or c.intended.tones for c in corpus_clips(data)}
    for clip, syl, label in zip(s.clip, s.syllable, s.label, strict=True):
        assert s.meta.tones[label] == by_clip[str(clip)][int(syl)]


def test_rows_carry_speaker_split_and_provenance(data, exported):
    s, _ = exported
    toml = (data / "corpora" / "aishell3" / "corpus.toml").read_text(encoding="utf-8")
    assert set(s.split) <= {"calib", "dev", "heldout"}
    assert all(str(sp).startswith("aishell3/") for sp in s.speaker)
    for sp, split in zip(s.speaker, s.split, strict=True):
        assert f'id = "{str(sp).split("/", 1)[1]}"' in toml
        assert split in dataset.SPLITS
    assert set(s.source) == {next(iter(set(c.source for c in corpus_clips(data))))}
    assert not s.synthetic.any() and set(s.transform) == {""}


def test_features_are_the_full_rust_feature_set_by_default(exported):
    s, out = exported
    assert s.meta.features == F.FULL.id == json.loads((out / dataset.META).read_text())["features"]
    assert s.features.shape[1:] == (7, 160) and s.scalars.shape[1:] == (10,)
    assert np.array_equal(s.features[:, TARGET, :], np.broadcast_to(F.FULL.target_mask, (len(s), 160)))
    assert np.isfinite(s.features).all()
    # The spectral channels carry the analysis's tracks: sonority in [0, 1], low band in [-1, 1].
    assert (s.features[:, F.SONORITY] >= 0).all() and (s.features[:, F.SONORITY] <= 1).all()
    assert s.features[:, F.SONORITY].max() > 0.3
    assert (np.abs(s.features[:, F.LOW_BAND]) <= 1).all() and np.abs(s.features[:, F.LOW_BAND]).max() > 0


@pytest.mark.parametrize("name", ["v1", "spectral", "context2"])
def test_a_narrower_export_is_the_full_one_narrowed(data, exported, tmp_path, name):
    """What makes one export enough for the ablation (R150): exporting a set directly gives the
    same bits as slicing it out of the full export."""
    s, _ = exported
    out = tmp_path / name
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--out", str(out), "--register-from", "speaker", "--features", name]) == 0  # fmt: skip
    direct = dataset.load(out)
    want = F.feature_set(name)
    assert direct.meta.features == want.id
    narrowed = s.narrow(want)
    for c in dataset.COLUMNS:
        np.testing.assert_array_equal(getattr(direct, c), getattr(narrowed, c), err_msg=c)


def test_an_unknown_feature_set_is_refused_by_the_cli(data, tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                  "--out", str(tmp_path / "o"), "--features", "v9"])  # fmt: skip
    assert "v9" in capsys.readouterr().err


def test_a_spectral_export_refuses_an_analysis_without_the_low_band(data, monkeypatch, capsys, tmp_path):
    """An analysis cached by a build before the track existed would give silent zeros."""
    real = export.Grader.analysis

    def old(self, clip, register_json):
        a = json.loads(real(self, clip, register_json))
        a.pop("low_band")
        return json.dumps(a)

    monkeypatch.setattr(export.Grader, "analysis", old)
    args = ["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--register-from",
            "speaker", "--no-cache"]  # fmt: skip
    assert cli.main([*args, "--out", str(tmp_path / "full")]) == 1
    assert "low-band" in capsys.readouterr().err
    assert cli.main([*args, "--out", str(tmp_path / "v1"), "--features", "v1"]) == 0


def test_the_template_answer_is_the_argmax_of_the_graded_pack(data, exported):
    """With --heard-threshold 0 every measured syllable is heard (R136): the export's template
    column is what `tkh eval` reports for the same clips."""
    s, _ = exported
    out = data / "eval.results.json"
    assert cli.main(["eval", "--data", str(data), "--select", "aishell3", "--pack", str(PACK), "--register-from",
                     "speaker", "--heard-threshold", "0", "--report", str(data / "eval.md"),
                     "--results", str(out)]) == 0  # fmt: skip
    heard = {(c["id"], i): syl["heard"] for c in json.loads(out.read_text())["clips"] for i, syl in enumerate(c["syllables"])}
    for clip, syl, t in zip(s.clip, s.syllable, s.template, strict=True):
        want = heard[(str(clip), int(syl))]
        assert (None if t == dataset.NOT_HEARD else s.meta.tones[t]) == want


def test_the_export_records_what_made_it(exported):
    s, out = exported
    assert s.meta.tones == ("1", "2", "3", "4", "5") and s.meta.lect == "cmn"
    assert s.meta.register_from == "speaker"
    assert s.meta.pack.endswith("cmn.toml") and len(s.meta.pack_sha256) == 64
    assert "--select aishell3" in s.meta.selection
    doc = json.loads((out / dataset.META).read_text())
    assert doc["schema"] == "tonalkit.nn-export.v1"


def test_an_export_is_deterministic_and_jobs_do_not_change_it(data, exported, tmp_path):
    s, _ = exported
    out = tmp_path / "again"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--out", str(out), "--register-from", "speaker", "--jobs", "3"]) == 0  # fmt: skip
    again = dataset.load(out)
    for c in dataset.COLUMNS:
        np.testing.assert_array_equal(getattr(again, c), getattr(s, c), err_msg=c)


def test_a_split_selector_exports_only_its_speakers(data, tmp_path):
    out = tmp_path / "heldout"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3:heldout", "--pack", str(PACK),
                     "--out", str(out), "--register-from", "speaker"]) == 0  # fmt: skip
    assert set(dataset.load(out).split) == {"heldout"}


def test_synthetic_clips_need_the_opt_in():
    assert export.refuse_synthetic([], allow=False) is None
    with pytest.raises(export.ExportRunError, match="--allow-synthetic"):
        export.refuse_synthetic(["c/x~swap~1"], allow=False)
    assert export.refuse_synthetic(["c/x~swap~1"], allow=True) is None


def test_the_cli_reports_errors(tmp_path, capsys):
    code = cli.main(["nn", "export", "--data", str(tmp_path), "--select", "nothing", "--pack", str(PACK),
                     "--out", str(tmp_path / "o")])  # fmt: skip
    assert code == 1
    assert "error:" in capsys.readouterr().err


def _export(data, out, *extra) -> int:
    return cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(PACK),
                     "--out", str(out), "--register-from", "speaker", *extra])  # fmt: skip


def test_a_default_export_says_its_spans_are_the_engines(exported):
    assert exported[0].meta.spans == "engine"


def test_default_segmentation_settings_export_exactly_the_same(data, exported, tmp_path):
    from tonekit_harness import segmentation as seg

    seg.save(seg.Segmentation(), tmp_path / "d.json")
    assert _export(data, tmp_path / "o", "--segmentation", str(tmp_path / "d.json")) == 0
    again = dataset.load(tmp_path / "o")
    for c in dataset.COLUMNS:
        np.testing.assert_array_equal(getattr(again, c), getattr(exported[0], c), err_msg=c)
    assert again.meta.spans == "engine"


def test_tuned_segmentation_moves_spans_and_is_recorded(data, exported, tmp_path):
    from tonekit_harness import segmentation as seg

    s = seg.Segmentation(dip_db=30.0, min_nucleus_gap=60, decode={"default_rate_s": 0.15})
    seg.save(s, tmp_path / "t.json")
    assert _export(data, tmp_path / "o", "--segmentation", str(tmp_path / "t.json")) == 0
    tuned = dataset.load(tmp_path / "o")
    assert tuned.meta.spans == s.label() and tuned.meta.spans.startswith("engine:")
    base = exported[0]
    key = lambda d: {(c, i): tuple(sp) for c, i, sp in zip(d.clip, d.syllable, d.span, strict=True)}  # noqa: E731
    a, b = key(base), key(tuned)
    assert a != b  # the span geometry moved
    assert set(tuned.label) <= set(base.label)


def test_segmentation_and_aligned_spans_are_refused_together(data, tmp_path, capsys):
    from tonekit_harness import segmentation as seg

    seg.save(seg.Segmentation(dip_db=3.0), tmp_path / "t.json")
    code = _export(data, tmp_path / "o", "--segmentation", str(tmp_path / "t.json"), "--spans-from", str(tmp_path))
    assert code == 1 and "give one" in capsys.readouterr().err


def test_a_bad_segmentation_file_fails_cleanly(data, tmp_path, capsys):
    (tmp_path / "bad.json").write_text("{}")
    assert _export(data, tmp_path / "o", "--segmentation", str(tmp_path / "bad.json")) == 1
    assert "tonalkit.segmentation.v1" in capsys.readouterr().err
