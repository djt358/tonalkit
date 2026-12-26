"""`tkh nn diagnose` (R151): where the held-out errors of a model and the templates fall, by span
quality, position, context and agreement, and what a rater heard on the same syllables, so that
span, label and pitch problems can be told apart before more model tuning."""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest
from adapt_support import aishell3_download
from nn_support import concat, syllables

from tonekit_harness import cli
from tonekit_harness.nn import dataset, diagnose, net, train
from tonekit_harness.nn import features as F
from tonekit_harness.rate.answers import import_answers
from tonekit_harness.repo import repo_root

SMALL = net.Shape(convs=((8, 5, 1), (8, 3, 2)), hidden=16, tones=("1", "2", "3", "4", "5"))
FAST = train.TrainOptions(epochs=8, batch=32, lr=1e-2, seed=0, shape=SMALL)


def in_clips(s: dataset.SyllableSet, per_clip: int, prefix: str = "x") -> dataset.SyllableSet:
    """`s` with its rows grouped into clips of `per_clip` syllables (in row order)."""
    n = len(s)
    clip = np.array([f"c/{prefix}{i // per_clip}" for i in range(n)])
    syllable = (np.arange(n) % per_clip).astype(np.int16)
    speaker = np.array([f"c/{prefix}spk{(i // per_clip) % 4}" for i in range(n)])
    return replace(s, clip=clip, syllable=syllable, speaker=speaker)


def mislabelled(s: dataset.SyllableSet, every: int) -> dataset.SyllableSet:
    """`s` with every `every`-th row's label moved one tone on, the templates hearing the tone
    really said (the features'): both classifiers then agree against the label there."""
    label, template = s.label.copy(), s.template.copy()
    rows = np.arange(0, len(s), every)
    template[rows] = label[rows]
    label[rows] = (label[rows] + 1) % len(s.meta.tones)
    return replace(s, label=label, template=template)


@pytest.fixture(scope="module")
def data() -> dataset.SyllableSet:
    return concat(
        syllables(300, seed=1, split="calib"),
        syllables(80, seed=2, split="dev"),
        mislabelled(in_clips(syllables(240, seed=3, split="heldout", template_accuracy=0.6, noise=0.8), 8), 7),
    )


@pytest.fixture(scope="module")
def model(tmp_path_factory, data) -> str:
    where = tmp_path_factory.mktemp("m") / "m"
    train.write(where, train.train(data, FAST), data.meta, FAST)
    return str(where)


@pytest.fixture(scope="module")
def result(data, model) -> diagnose.Diagnosis:
    return diagnose.diagnose(data, model)


# ---- the pieces ---------------------------------------------------------------------------------


def test_voiced_fraction_reads_the_target_block_of_each_set():
    for fs in F.SETS.values():
        x = np.zeros((3, fs.channels, fs.frames), np.float32)
        lo = fs.context * 32
        x[0, F.VOICING, lo : lo + 32] = 0.9
        x[1, F.VOICING, lo : lo + 8] = 0.5
        x[2, F.VOICING, :lo] = 1.0  # voiced only outside the target
        assert diagnose.voiced_fraction(x, fs).tolist() == [1.0, 0.25, 0.0]


def test_positions_and_neighbours_follow_the_clip_and_syllable_index():
    clip = np.array(["a", "a", "a", "b", "c", "c", "c"])
    syl = np.array([0, 1, 2, 0, 0, 2, 3], np.int16)
    label = np.array([0, 2, 2, 1, 3, 4, 0], np.int16)
    pos = diagnose.positions(clip, syl)
    assert pos.tolist() == ["first", "middle", "last", "only", "first", "middle", "last"]
    prev, nxt = diagnose.neighbours(clip, syl, label)
    # c's syllable 1 has no row (an empty span): syllable 0 has no next, syllable 2 no previous.
    assert prev.tolist() == [-1, 0, 2, -1, -1, -1, 4]
    assert nxt.tolist() == [2, 2, -1, -1, -1, 0, -1]


def test_neighbours_do_not_depend_on_row_order():
    clip = np.array(["a", "a", "a"])
    syl = np.array([2, 0, 1], np.int16)
    label = np.array([3, 1, 2], np.int16)
    prev, nxt = diagnose.neighbours(clip, syl, label)
    assert prev.tolist() == [2, -1, 1] and nxt.tolist() == [-1, 2, 3]


def test_categories_say_who_was_wrong_and_whether_they_agree():
    label = np.array([0, 0, 0, 0, 0])
    model = np.array([0, 1, 0, 2, 2])
    templ = np.array([0, 0, 3, 2, 4])
    assert diagnose.categories(label, model, templ).tolist() == [
        "both right", "model wrong", "templates wrong", "agree wrong", "differ wrong",
    ]  # fmt: skip


def test_dispersion_is_one_for_independent_errors_and_grows_when_they_cluster():
    rng = np.random.default_rng(0)
    clip = np.repeat(np.arange(400), 10).astype(str)
    group = np.repeat(np.arange(4), 1000).astype(str)
    independent = rng.random(4000) < 0.3
    assert diagnose.dispersion(independent, clip, group) == pytest.approx(1.0, abs=0.15)
    # Whole clips wrong or right, at the same overall rate.
    clustered = np.repeat(rng.random(400) < 0.3, 10)
    assert diagnose.dispersion(clustered, clip, group) > 5
    # A speaker effect alone is not clip clustering: rates differ by group, independent within.
    rates = np.repeat([0.1, 0.2, 0.5, 0.7], 1000)
    by_speaker = rng.random(4000) < rates
    assert diagnose.dispersion(by_speaker, clip, group) == pytest.approx(1.0, abs=0.15)
    assert diagnose.dispersion(by_speaker, clip, np.zeros(4000).astype(str)) > 1.2


def test_dispersion_with_no_variance_to_explain_is_none():
    clip = np.array(["a", "a", "b", "b"])
    assert diagnose.dispersion(np.zeros(4, bool), clip, np.zeros(4).astype(str)) is None
    assert diagnose.dispersion(np.ones(4, bool), clip, np.zeros(4).astype(str)) is None


def test_agreement_against_the_label_is_compared_with_independent_errors():
    """Two classifiers that err independently agree on a wrong tone at the rate their confusion
    rows predict; a wrong label makes both 'err' the same way, far above it."""
    rng = np.random.default_rng(1)
    n, tones = 6000, 5
    label = rng.integers(0, tones, n)
    flip = lambda p: np.where(rng.random(n) < p, (label + rng.integers(1, tones, n)) % tones, label)
    obs, exp = diagnose.agreement_against_label(label, flip(0.3), flip(0.3), tones)
    assert obs == pytest.approx(exp, rel=0.25)
    noisy = label.copy()
    bad = rng.random(n) < 0.15
    truth = np.where(bad, (label + 1) % tones, label)  # what was really said
    model = np.where(rng.random(n) < 0.2, (truth + 2) % tones, truth)
    templ = np.where(rng.random(n) < 0.2, (truth + 3) % tones, truth)
    obs, exp = diagnose.agreement_against_label(noisy, model, templ, tones)
    assert obs > 3 * exp


def test_buckets_cover_every_row_once():
    v = np.array([0.0, 0.1, 0.3, 0.5, 0.74, 0.75, 1.0])
    b = diagnose.bucket(v, diagnose.VOICED_EDGES)
    assert b.tolist() == ["0-0.25", "0-0.25", "0.25-0.5", "0.5-0.75", "0.5-0.75", "0.75-1", "0.75-1"]


# ---- the diagnosis ------------------------------------------------------------------------------


def test_the_diagnosis_reads_the_splits_real_rows_with_the_rust_model(result, data):
    rows = data.select((data.split == "heldout") & ~data.synthetic.astype(bool))
    assert result.n == len(rows) == 240
    assert result.model_accuracy == pytest.approx(float((result.model == result.label).mean()))
    assert result.template_accuracy == pytest.approx(float((rows.template == rows.label).mean()))
    assert set(result.category) <= set(diagnose.CATEGORIES)


def test_every_slice_counts_every_row(result):
    for name, sl in result.slices.items():
        assert sum(r.n for r in sl) == result.n, name
        for r in sl:
            assert 0 <= r.model <= 1 and 0 <= r.templates <= 1


def test_calib_is_refused(data, model):
    with pytest.raises(diagnose.DiagnoseError, match="calib"):
        diagnose.diagnose(data, model, split="calib")


def test_planted_label_errors_show_as_agreement_far_above_independent(result):
    obs, exp = result.agreement
    assert obs > 0.1 and obs > 2 * exp  # the planted shift also raises what independence expects


def test_the_report_names_each_hypothesis_and_its_evidence(result):
    text = diagnose.report(result)
    for heading in ("## Agreement against the label", "## Span quality", "## Position in the clip",
                    "## Errors clustered in clips", "## Context", "## What to listen to"):  # fmt: skip
        assert heading in text, heading
    assert "not a verdict" in text.lower()


def test_the_diagnosis_is_deterministic(data, model, result):
    again = diagnose.diagnose(data, model)
    assert diagnose.report(again) == diagnose.report(result)


# ---- the listening sample -----------------------------------------------------------------------


def test_suspects_are_half_agreement_clips_and_half_random_others(result):
    clips = diagnose.suspect_clips(result, 10, seed=0)
    assert len(clips) == len(set(clips)) == 10
    agree = {c for c, k in zip(result.clip, result.category, strict=True) if k == "agree wrong"}
    ranked = [c for c in clips if c in agree]
    assert len(ranked) >= 5
    assert clips == diagnose.suspect_clips(result, 10, seed=0)
    assert clips != diagnose.suspect_clips(result, 10, seed=1)


def test_asking_for_more_suspects_than_clips_gives_every_clip(result):
    every = set(result.clip.tolist())
    assert set(diagnose.suspect_clips(result, 10_000, seed=0)) == every


def write_batch(root, batch, clips: dict[str, tuple[list[str], list[str | None]]]):
    """A rated batch as tkh rate leaves it: key.json and answers.json. `clips` maps a clip id
    (corpus-qualified) to (the corpus tones, the rater's answers)."""
    d = root / f"rate-{batch}"
    d.mkdir(parents=True)
    key = {"schema": "tonekit.rater-key.v1", "batch": batch, "corpus": "c", "rater": "ab",
           "tone_ids": ["1", "2", "3", "4", "5"],
           "clips": {str(i): {"clip": cid.split("/", 1)[1], "tones": t, "set": "x", "label": "correct"}
                     for i, (cid, (t, _)) in enumerate(clips.items(), 1)}}  # fmt: skip
    answers = {"schema": "tonekit.rater-answers.v1", "batch": batch,
               "answers": [{"n": i, "tones": a} for i, (_, a) in enumerate(clips.values(), 1)]}  # fmt: skip
    (d / "key.json").write_text(json.dumps(key))
    (d / "answers.json").write_text(json.dumps(answers))
    return d


def test_rated_syllables_join_the_diagnosis_by_clip_and_syllable(result, tmp_path):
    tones = result.tones
    first = result.clip[0]
    idx = np.flatnonzero(result.clip == first)
    order = idx[np.argsort(result.syllable[idx])]
    said = [tones[result.label[i]] for i in order]
    heard: list[str | None] = [tones[result.model[i]] for i in order]
    heard[0] = "?"
    heard[1] = None
    d = write_batch(tmp_path, "c-ab-001", {first: (said, heard)})
    r = diagnose.rated(result, [d])
    assert sum(c.n for c in r.values()) == len(order) - 2  # can't tell and unanswered are left out
    for cat, c in r.items():
        assert c.rater_model == c.n, cat  # the rater "heard" what the model said
    assert r["both right"].rater_label == r["both right"].n


def test_a_rated_clip_the_export_does_not_have_is_an_error(result, tmp_path):
    d = write_batch(tmp_path, "c-ab-002", {"c/nope": (["1"], ["1"])})
    with pytest.raises(diagnose.DiagnoseError, match="nope"):
        diagnose.rated(result, [d])


def test_a_batch_whose_tones_disagree_with_the_export_is_an_error(result, tmp_path):
    first = result.clip[0]
    n = int((result.clip == first).sum())
    d = write_batch(tmp_path, "c-ab-003", {first: (["9"] * n, ["1"] * n)})
    with pytest.raises(diagnose.DiagnoseError, match="tones"):
        diagnose.rated(result, [d])


def test_an_unanswered_batch_is_an_error(result, tmp_path):
    first = result.clip[0]
    d = write_batch(tmp_path, "c-ab-004", {first: (["1"], ["1"])})
    (d / "answers.json").unlink()
    with pytest.raises(diagnose.DiagnoseError, match="tkh rate import"):
        diagnose.rated(result, [d])


# ---- the CLI ------------------------------------------------------------------------------------


def test_the_cli_writes_the_report_and_the_clip_list(tmp_path, data, model, capsys):
    dataset.save(data, tmp_path / "e")
    out, clips = tmp_path / "diag.md", tmp_path / "clips.txt"
    code = cli.main(["nn", "diagnose", str(tmp_path / "e"), "--model", model, "--report", str(out),
                     "--suspects", str(clips), "--suspect-clips", "6"])  # fmt: skip
    assert code == 0
    assert "## Agreement against the label" in out.read_text()
    listed = clips.read_text().split()
    assert len(listed) == 6 and all(c.startswith("c/") for c in listed)
    assert "tkh rate make" in capsys.readouterr().out


def test_the_cli_reports_errors(tmp_path, capsys):
    assert cli.main(["nn", "diagnose", str(tmp_path / "none"), "--model", str(tmp_path), "--report",
                     str(tmp_path / "r.md")]) == 1  # fmt: skip
    assert "error:" in capsys.readouterr().err


# ---- end to end on an AISHELL-3-shaped corpus ---------------------------------------------------


def test_suspects_feed_a_rater_batch_and_its_answers_come_back(tmp_path, capsys):
    """adapt -> export -> train -> diagnose --suspects -> tkh rate make --clips -> rated answers ->
    diagnose --rated, on a tiny synthetic download (no recording of anyone)."""
    pack = repo_root() / "packs" / "cmn" / "cmn.toml"
    data = tmp_path / "data"
    assert cli.main(["adapt", "aishell3", str(aishell3_download(tmp_path / "dl")), "--data", str(data)]) == 0
    export = tmp_path / "export"
    assert cli.main(["nn", "export", "--data", str(data), "--select", "aishell3", "--pack", str(pack), "--out",
                     str(export), "--register-from", "speaker", "--features", "v1"]) == 0  # fmt: skip
    s = dataset.load(export)
    split = next(sp for sp in ("heldout", "dev", "gate") if (s.split == sp).any())
    model = tmp_path / "model"
    calib = replace(s, split=np.where(s.split == split, split, "calib"))
    opts = replace(FAST, epochs=1)
    train.write(model, train.train(calib, opts), s.meta, opts)
    clips, out = tmp_path / "clips.txt", tmp_path / "diag.md"
    assert cli.main(["nn", "diagnose", str(export), "--model", str(model), "--split", split, "--report", str(out),
                     "--suspects", str(clips), "--suspect-clips", "2"]) == 0  # fmt: skip
    listed = clips.read_text().split()
    assert 1 <= len(listed) <= 2 and all(c.startswith("aishell3/") for c in listed)
    capsys.readouterr()
    assert cli.main(["rate", "make", "--corpus", "aishell3", "--rater", "ab", "--clips", str(clips), "--data", str(data),
                     "--size", str(len(listed))]) == 0  # fmt: skip
    batch = data / "review" / "rate-aishell3-ab-001"
    key = json.loads((batch / "key.json").read_text())
    assert {f"aishell3/{e['clip']}" for e in key["clips"].values()} == set(listed)
    # The rater hears exactly the corpus's tones.
    answers = {"schema": "tonekit.rater-answers.v1", "batch": key["batch"], "rater": "ab", "saved_at": "2026-12-26T00:00:00Z",
               "answers": [{"n": int(n), "tones": e["tones"]} for n, e in key["clips"].items()]}  # fmt: skip
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    import_answers(data, tmp_path / "answers.json")
    assert cli.main(["nn", "diagnose", str(export), "--model", str(model), "--split", split, "--report", str(out),
                     "--rated", str(batch)]) == 0  # fmt: skip
    text = out.read_text()
    assert "| Kind | Rated | Rater = label |" in text
    assert "| both right |" in text
