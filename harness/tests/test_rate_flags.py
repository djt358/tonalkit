"""A second rater's disagreements become flags for another listen (ruling R138): read from the rate
batches already under the data root, compared with what the manifest says now, shown first on the
review page, and never a change to a label. A decision DJ makes after the import clears the flag;
purge clears it with the batch."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import pytest
from relabel_support import CODE, CORPUS, decision, make_corpus, relabel
from test_rate import answers_for, make, write_answers

from tonekit_harness.intake.purge import purge_session
from tonekit_harness.rate.answers import import_answers
from tonekit_harness.rate.flags import FlagError, relisten_flags
from tonekit_harness.relabel.state import corpus_state
from tonekit_harness.repo import repo_root
from tonekit_harness.review.view import ReviewOptions, page_data

IMPORTED = datetime(2026, 12, 15, 10, tzinfo=UTC)
G01C = f"{CODE}-g01-c"


def flip(tone: str) -> str:
    return "2" if tone != "2" else "3"


@pytest.fixture
def root(tmp_path):
    return make_corpus(tmp_path)


def rate(root, tmp_path, pick, *, rater="LW", now=IMPORTED):
    b = make(root, rater=rater)
    import_answers(root, write_answers(tmp_path, answers_for(b.dir, pick)), now=now)
    return b


def flags(root):
    return relisten_flags(root, corpus_state(root, CORPUS))


def review(root):
    return page_data(ReviewOptions(root=root, corpus_id=CORPUS, repo=repo_root()))


def test_a_disagreement_is_flagged_with_what_the_rater_heard(root, tmp_path):
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C and i == 0 else t)
    got = flags(root)
    assert list(got) == [G01C]
    (f,) = got[G01C]
    assert f.rater == "LW" and f.batch == f"{CORPUS}-LW-001" and f.heard[0] != f.corpus[0] and f.heard[1:] == f.corpus[1:]


def test_agreement_cant_tell_and_unanswered_are_not_flags(root, tmp_path):
    picks = iter(["?", None])
    rate(root, tmp_path, lambda clip, i, t: next(picks, t) if clip == G01C else t)
    assert flags(root) == {}


def test_importing_never_changes_the_manifest_or_the_relabel_log(root, tmp_path):
    corpus = root / "corpora" / CORPUS
    before = {p.name: p.read_bytes() for p in corpus.iterdir() if p.is_file()}
    rate(root, tmp_path, lambda clip, i, t: flip(t))
    assert {p.name: p.read_bytes() for p in corpus.iterdir() if p.is_file()} == before


def test_the_import_records_when_it_happened(root, tmp_path):
    b = rate(root, tmp_path, lambda clip, i, t: t)
    assert json.loads((b.dir / "answers.json").read_text())["imported_at"] == "2026-12-15T10:00:00+00:00"


def test_a_decision_after_the_import_clears_the_flag(root, tmp_path):
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t)
    relabel(root, decision(G01C, "as_card", at="2026-12-15T11:00:00Z"))
    assert flags(root) == {}


def test_a_decision_before_the_import_leaves_the_flag(root, tmp_path):
    relabel(root, decision(G01C, "as_card", at="2026-12-14T09:00:00Z"))
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t)
    assert list(flags(root)) == [G01C]


def test_the_comparison_is_with_the_manifest_now(root, tmp_path):
    """DJ relabelled the clip to what the rater later heard: nothing left to listen to."""
    st = corpus_state(root, CORPUS).clips[G01C]
    heard = [flip(t) for t in st.original.produced_tones or st.original.intended.tones]
    relabel(root, decision(G01C, "heard", heard, at="2026-12-14T09:00:00Z"))
    rate(root, tmp_path, lambda clip, i, t: heard[i] if clip == G01C else t)
    assert G01C not in flags(root)


def test_an_excluded_clip_is_not_flagged(root, tmp_path):
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t)
    relabel(root, decision(G01C, "exclude", at="2026-12-14T09:00:00Z"))
    assert flags(root) == {}


def test_two_raters_disagreeing_on_one_clip_give_two_flags_in_batch_order(root, tmp_path):
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t, rater="LW")
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t, rater="AB")
    assert [f.rater for f in flags(root)[G01C]] == ["AB", "LW"]


def test_a_batch_without_answers_or_of_another_corpus_gives_no_flags(root, tmp_path):
    make(root)
    other = root / "review" / "rate-other-LW-001"
    other.mkdir(parents=True)
    (other / "key.json").write_text(json.dumps({"corpus": "other", "clips": {}}))
    (other / "answers.json").write_text(json.dumps({"answers": []}))
    assert flags(root) == {}


def test_an_old_import_without_a_time_uses_the_files_time(root, tmp_path):
    b = rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t)
    doc = json.loads((b.dir / "answers.json").read_text())
    del doc["imported_at"]
    (b.dir / "answers.json").write_text(json.dumps(doc))
    os.utime(b.dir / "answers.json", (IMPORTED.timestamp(),) * 2)
    relabel(root, decision(G01C, "as_card", at="2026-12-15T09:00:00Z"))  # before the file's time
    assert list(flags(root)) == [G01C]


def test_a_damaged_answers_file_is_an_error_naming_the_batch(root, tmp_path):
    b = rate(root, tmp_path, lambda clip, i, t: t)
    (b.dir / "answers.json").write_text("{not json")
    with pytest.raises(FlagError, match=f"rate-{CORPUS}-LW-001"):
        flags(root)


def test_the_review_page_puts_flagged_clips_first_and_shows_the_rater(root, tmp_path):
    last = f"{CODE}-m01-a"
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == last else t)
    data = review(root)
    first = data["clips"][0]
    assert first["id"] == last
    assert first["second_rater"] == [{"rater": "LW", "heard": flags(root)[last][0].heard}]
    assert all(c["second_rater"] is None for c in data["clips"][1:])


def test_purge_takes_the_flags_with_the_batch(root, tmp_path):
    rate(root, tmp_path, lambda clip, i, t: flip(t) if clip == G01C else t)
    purge_session(root, CODE, repo=repo_root(), cache_dir=tmp_path / "cache")
    assert not any((root / "review").glob("rate-*")) if (root / "review").exists() else True


def test_the_import_and_review_commands_say_how_many_are_flagged(root, tmp_path, capsys):
    from intake_support import tkh

    b = make(root)
    path = write_answers(tmp_path, answers_for(b.dir, lambda clip, i, t: flip(t) if clip == G01C else t))
    code, out, err = tkh(capsys, "rate", "import", str(path), "--data", str(root))
    assert code == 0, err
    assert "1 clip flagged for another listen; they come first in tkh review" in out
    code, out, err = tkh(capsys, "review", "--corpus", CORPUS, "--data", str(root))
    assert code == 0, err
    assert "first the 1 a second rater heard otherwise" in out
