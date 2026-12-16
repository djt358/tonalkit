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
from tonekit_harness.nn.features import TARGET, TARGET_MASK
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


def test_features_are_the_rust_feature_set(exported):
    s, _ = exported
    assert s.features.shape[1:] == (5, 96) and s.scalars.shape[1:] == (10,)
    assert np.array_equal(s.features[:, TARGET, :], np.broadcast_to(TARGET_MASK, (len(s), 96)))
    assert np.isfinite(s.features).all()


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
