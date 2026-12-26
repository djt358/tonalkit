"""`tkh rate`: a blind batch for a second native rater (a page and its clips, in one folder to send
her), and her answers read back as agreement with the corpus's labels. The batch never shows a
session code, a clip id, the card's characters or its tones; purge removes a batch that holds a
session's clips."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from intake_support import tkh, tree
from relabel_support import CODE, CORPUS, decision, make_corpus, relabel

from tonekit_harness.intake.review_pages import review_pages_mentioning
from tonekit_harness.rate.agreement import cohen_kappa
from tonekit_harness.rate.batch import BatchOptions, RateError, make_batch
from tonekit_harness.rate.answers import import_answers
from tonekit_harness.repo import repo_root

RATED = ["g01-c", "g01-e", "g02-c", "g02-e", "t01-c", "t01-e", "m01-a"]  # r01 is the register drill


@pytest.fixture
def root(tmp_path):
    return make_corpus(tmp_path)


def make(root: Path, **kw):
    return make_batch(BatchOptions(root=root, corpus_id=CORPUS, repo=repo_root(), rater=kw.pop("rater", "LW"), **kw))


def page_data(batch_dir: Path) -> dict:
    html = (batch_dir / "send" / "index.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script type="application/json" id="rate-data">(.*?)</script>', html, re.S)[1])


def answers_for(batch_dir: Path, pick) -> dict:
    """An answers file as the page saves it: `pick(clip_id, syllable_index, label_tone)` per syllable."""
    data = page_data(batch_dir)
    key = json.loads((batch_dir / "key.json").read_text(encoding="utf-8"))
    out = []
    for clip in data["clips"]:
        entry = key["clips"][str(clip["n"])]
        out.append({"n": clip["n"], "tones": [pick(entry["clip"], i, t) for i, t in enumerate(entry["tones"])]})
    return {"schema": "tonekit.rater-answers.v1", "batch": data["batch"], "rater": data["rater"],
            "saved_at": "2026-12-15T10:00:00Z", "answers": out}  # fmt: skip


def write_answers(tmp_path: Path, doc: dict) -> Path:
    path = tmp_path / "answers.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# ---- the batch ------------------------------------------------------------------------------


def test_a_batch_holds_every_graded_clip_once_with_its_audio_beside_the_page(root):
    b = make(root)
    assert b.dir == root / "review" / f"rate-{CORPUS}-LW-001"
    data = page_data(b.dir)
    assert data["batch"] == f"{CORPUS}-LW-001" and data["rater"] == "LW"
    assert len(data["clips"]) == len(RATED)
    for clip in data["clips"]:
        assert (b.dir / "send" / clip["audio"]).is_file()
        assert re.fullmatch(r"clips/\d{3}\.wav", clip["audio"])
    key = json.loads((b.dir / "key.json").read_text(encoding="utf-8"))
    assert sorted(e["clip"] for e in key["clips"].values()) == sorted(f"{CODE}-{c}" for c in RATED)


def test_the_send_folder_is_blind(root):
    b = make(root)
    sent = tree(b.dir / "send")
    assert set(sent) == {"index.html"} | {f"clips/{i:03d}.wav" for i in range(1, len(RATED) + 1)}
    html = sent["index.html"].decode("utf-8")
    assert CODE not in html and CODE.lower() not in html and "v-k7q2md" not in html
    assert not any(ch in html for ch in "一杯水睡本书"), "no card characters"
    data = page_data(b.dir)
    for clip in data["clips"]:
        assert set(clip) == {"n", "audio", "syllables"}
        for s in clip["syllables"]:
            assert not re.search(r"[1-5]|[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ]", s), s  # toneless pinyin only
    assert [t["id"] for t in data["tones"]] == ["1", "2", "3", "4", "5"]


def test_the_page_loads_nothing_from_the_network(root):
    b = make(root)
    html = (b.dir / "send" / "index.html").read_text(encoding="utf-8")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)[1]
    assert "default-src &#x27;none&#x27;" in csp and "connect-src &#x27;none&#x27;" in csp
    assert not re.search(r"(src|href)=\"https?:", html)


def test_the_order_is_shuffled_but_the_same_for_the_same_batch(tmp_path):
    a, b = make_corpus(tmp_path / "a"), make_corpus(tmp_path / "b")
    key = lambda r: [e["clip"] for e in json.loads((make(r).dir / "key.json").read_text())["clips"].values()]  # noqa: E731
    assert key(a) == key(b)


def test_size_caps_a_batch_and_the_next_batch_takes_the_clips_not_yet_sent(root):
    first = make(root, size=4)
    second = make(root, size=4)
    k1 = {e["clip"] for e in json.loads((first.dir / "key.json").read_text())["clips"].values()}
    k2 = {e["clip"] for e in json.loads((second.dir / "key.json").read_text())["clips"].values()}
    assert len(k1) == 4 and len(k2) == 3 and not k1 & k2
    assert second.dir.name.endswith("-LW-002")
    with pytest.raises(RateError, match="every clip"):
        make(root)
    # another rater starts from the beginning
    assert len(json.loads((make(root, rater="QX").dir / "key.json").read_text())["clips"]) == len(RATED)


def test_filters_and_bad_options_are_refused(root):
    assert len(page_data(make(root, sets=("gate",)).dir)["clips"]) == 4
    with pytest.raises(RateError, match="no clips"):
        make(root, speakers=("v-nobody",))
    for rater in ("", "a b", "x" * 21, "../up"):
        with pytest.raises(RateError, match="rater"):
            make(root, rater=rater)
    with pytest.raises(RateError, match="size"):
        make(root, size=0)


def test_an_excluded_clip_is_not_sent(root):
    relabel(root, decision(f"{CODE}-g02-c", "exclude"))
    keys = json.loads((make(root).dir / "key.json").read_text())["clips"].values()
    assert f"{CODE}-g02-c" not in {e["clip"] for e in keys}


def test_purge_removes_a_batch_that_holds_the_session(root):
    b = make(root)
    assert b.dir in review_pages_mentioning(root, CODE)


# ---- agreement ------------------------------------------------------------------------------


def test_cohen_kappa():
    assert cohen_kappa([("1", "1"), ("2", "2"), ("3", "3"), ("4", "4")]) == pytest.approx(1.0)
    # 50% agreement where chance is 50%: no better than chance
    assert cohen_kappa([("1", "1"), ("1", "2"), ("2", "1"), ("2", "2")]) == pytest.approx(0.0)
    # textbook: po 0.7, pe 0.5
    pairs = [("1", "1")] * 20 + [("1", "2")] * 5 + [("2", "1")] * 10 + [("2", "2")] * 15
    assert cohen_kappa(pairs) == pytest.approx(0.4)
    assert cohen_kappa([]) is None
    assert cohen_kappa([("1", "1"), ("1", "1")]) is None  # one category only: chance is 1


# ---- answers --------------------------------------------------------------------------------


def test_full_agreement_reports_it_and_keeps_the_answers_with_the_batch(root, tmp_path):
    b = make(root)
    result = import_answers(root, write_answers(tmp_path, answers_for(b.dir, lambda c, i, t: t)))
    assert result.compared == result.agreed and result.disagreements == []
    assert result.kappa == pytest.approx(1.0)
    assert (b.dir / "answers.json").is_file()
    report = result.report.read_text(encoding="utf-8")
    assert result.report == root / "reports" / f"rate-{CORPUS}-LW-001.md"
    assert "100.0%" in report


def test_disagreements_and_cant_tell_are_counted_apart(root, tmp_path):
    b = make(root)
    target = f"{CODE}-g02-c"

    def pick(clip, i, t):
        if clip == target and i == 1:
            return "3" if t != "3" else "2"
        if clip == f"{CODE}-t01-c" and i == 0:
            return "?"
        return t

    result = import_answers(root, write_answers(tmp_path, answers_for(b.dir, pick)))
    assert result.cant_tell == 1
    assert result.compared == result.agreed + 1
    assert [(d.clip, d.syllable) for d in result.disagreements] == [(target, 1)]
    assert target in result.report.read_text(encoding="utf-8")


def test_answers_are_checked_against_the_batch_and_nothing_is_written_when_refused(root, tmp_path):
    b = make(root)
    good = answers_for(b.dir, lambda c, i, t: t)
    bad = [
        {**good, "schema": "other"},
        {**good, "batch": f"{CORPUS}-LW-009"},
        {**good, "answers": good["answers"] + [{"n": 999, "tones": ["1"]}]},
        {**good, "answers": [{**good["answers"][0], "tones": good["answers"][0]["tones"] + ["1"]}]},
        {**good, "answers": [{**good["answers"][0], "tones": ["7"] * len(good["answers"][0]["tones"])}]},
    ]
    for doc in bad:
        before = tree(root)
        with pytest.raises(RateError):
            import_answers(root, write_answers(tmp_path, doc))
        assert tree(root) == before
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RateError):
        import_answers(root, path)


def test_unanswered_syllables_are_left_out(root, tmp_path):
    b = make(root)
    result = import_answers(root, write_answers(tmp_path, answers_for(b.dir, lambda c, i, t: None)))
    assert result.compared == 0 and result.kappa is None and result.unanswered > 0
    assert f"0 of {len(RATED)} clips answered" in result.report.read_text(encoding="utf-8")


# ---- the command ----------------------------------------------------------------------------


def test_cli_make_and_import(root, tmp_path, capsys):
    code, out, err = tkh(capsys, "rate", "make", "--corpus", CORPUS, "--rater", "LW", "--data", str(root))
    assert code == 0, err
    assert "send" in out
    b = root / "review" / f"rate-{CORPUS}-LW-001"
    answers = write_answers(tmp_path, answers_for(b, lambda c, i, t: t))
    code, out, err = tkh(capsys, "rate", "import", str(answers), "--data", str(root))
    assert code == 0, err
    assert "agree" in out
    code, _, err = tkh(capsys, "rate", "import", str(tmp_path / "missing.json"), "--data", str(root))
    assert code == 1 and "error" in err


# ---- a chosen list of clips (R151) ----------------------------------------------------------


def sent(b) -> set[str]:
    return {e["clip"] for e in json.loads((b.dir / "key.json").read_text())["clips"].values()}


def test_clips_limits_a_batch_to_the_listed_clips_qualified_or_not(root):
    chosen = (f"{CODE}-g01-c", f"{CORPUS}/{CODE}-t01-e", f"{CODE}-m01-a")
    assert sent(make(root, clips=chosen)) == {f"{CODE}-g01-c", f"{CODE}-t01-e", f"{CODE}-m01-a"}


def test_listed_clips_still_obey_the_set_filter_and_the_register_drill_is_skipped(root):
    assert sent(make(root, clips=(f"{CODE}-g01-c", f"{CODE}-t01-e"), sets=("gate",))) == {f"{CODE}-g01-c"}
    with pytest.raises(RateError, match="no clips"):
        make(root, clips=(f"{CODE}-r01",), rater="QX")


def test_a_listed_clip_the_corpus_lacks_is_refused_by_name(root):
    with pytest.raises(RateError, match="v-nope-x1"):
        make(root, clips=(f"{CODE}-g01-c", "v-nope-x1"))
    with pytest.raises(RateError, match="other-corpus"):
        make(root, clips=(f"other-corpus/{CODE}-g01-c",))


def test_cli_make_reads_a_clip_list_file(root, tmp_path, capsys):
    listed = tmp_path / "clips.txt"
    listed.write_text(f"{CORPUS}/{CODE}-g01-c\n\n{CORPUS}/{CODE}-g02-e\n", encoding="utf-8")
    code, out, err = tkh(capsys, "rate", "make", "--corpus", CORPUS, "--rater", "LW", "--clips", str(listed),
                         "--data", str(root))  # fmt: skip
    assert code == 0, err
    assert "2 clips" in out
    code, _, err = tkh(capsys, "rate", "make", "--corpus", CORPUS, "--rater", "QX", "--clips",
                       str(tmp_path / "none.txt"), "--data", str(root))  # fmt: skip
    assert code == 1 and "error" in err
