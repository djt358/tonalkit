"""`tkh pull`: what it prints, its exit codes, and that it never prints the secret (R135)."""

from __future__ import annotations

import pytest
from intake_support import kit_bundle, tkh
from test_pull_run import ENV, Bucket

from tonekit_harness.pull import cli as pull_cli
from tonekit_harness.pull.r2 import ENV_SECRET


@pytest.fixture
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)


def use(monkeypatch, bucket):
    monkeypatch.setattr(pull_cli, "TRANSPORT", bucket)


def test_without_credentials_it_names_them_and_fetches_nothing(monkeypatch, capsys, tmp_path):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    code, out, err = tkh(capsys, "pull", "--data", str(tmp_path / "d"))
    assert code == 1 and "TONALKIT_R2_ACCOUNT_ID" in err and not (tmp_path / "d").exists()


def test_a_pull_says_what_it_fetched_and_what_to_run_next(monkeypatch, capsys, tmp_path, env):
    zipped = kit_bundle(tmp_path / "src", "K7Q2MD").read_bytes()
    use(monkeypatch, Bucket({"quarantine/s05-v1/K7Q2MD.zip": zipped, "quarantine/readme.txt": b"x"}))
    code, out, err = tkh(capsys, "pull", "--data", str(tmp_path / "d"))
    assert code == 0, err
    assert "fetched quarantine/s05-v1/K7Q2MD.zip" in out
    assert "left alone quarantine/readme.txt" in out
    assert "tkh intake" in out and "tonalkit-s05-v1-K7Q2MD.zip" in out
    assert ENV[ENV_SECRET] not in out + err


def test_dry_run_says_what_it_would_fetch(monkeypatch, capsys, tmp_path, env):
    use(monkeypatch, Bucket({"quarantine/s05-v1/K7Q2MD.zip": kit_bundle(tmp_path / "s", "K7Q2MD").read_bytes()}))
    code, out, _ = tkh(capsys, "pull", "--dry-run", "--data", str(tmp_path / "d"))
    assert code == 0 and "would fetch quarantine/s05-v1/K7Q2MD.zip" in out and not (tmp_path / "d").exists()


def test_intake_takes_them_in_and_prints_the_eval_command(monkeypatch, capsys, tmp_path, env):
    use(monkeypatch, Bucket({"quarantine/s05-v1/K7Q2MD.zip": kit_bundle(tmp_path / "s", "K7Q2MD").read_bytes()}))
    code, out, err = tkh(capsys, "pull", "--intake", "--data", str(tmp_path / "d"))
    assert code == 0, err
    assert "intake K7Q2MD" in out and "split gate" in out and "tkh eval" in out
    assert "tkh rate make --corpus volunteers-s05-v1" in out  # a second listener for the new clips


def test_a_failed_fetch_exits_one_but_keeps_the_others(monkeypatch, capsys, tmp_path, env):
    bad, good = "quarantine/s05-v1/K7Q2MD.zip", "quarantine/s05-v1/ABC234.zip"
    use(monkeypatch, Bucket({bad: kit_bundle(tmp_path / "a", "K7Q2MD").read_bytes(),
                             good: kit_bundle(tmp_path / "b", "ABC234").read_bytes()}, corrupt={bad}))  # fmt: skip
    code, out, err = tkh(capsys, "pull", "--data", str(tmp_path / "d"))
    assert code == 1 and f"error: {bad}" in err and "fetched quarantine/s05-v1/ABC234.zip" in out


def test_a_refused_intake_exits_one(monkeypatch, capsys, tmp_path, env):
    use(monkeypatch, Bucket({"quarantine/s05-v1/K7Q2MD.zip": b"PK\x05\x06" + b"\0" * 18}))
    code, out, err = tkh(capsys, "pull", "--intake", "--data", str(tmp_path / "d"))
    assert code == 1 and "tonalkit-s05-v1-K7Q2MD.zip" in err and "stays in" in err


def test_a_purged_session_still_in_the_bucket_is_called_out(monkeypatch, capsys, tmp_path, env):
    from datetime import UTC, datetime

    from tonekit_harness.contracts.registry import PurgeRecord
    from tonekit_harness.intake.purge_log import append_purge_record

    root = tmp_path / "d"
    append_purge_record(root, PurgeRecord(session="K7Q2MD", purged_at=datetime(2026, 12, 1, tzinfo=UTC), files_removed=0, corpora=[]))
    use(monkeypatch, Bucket({"quarantine/s05-v1/K7Q2MD.zip": b"zz"}))
    code, out, _ = tkh(capsys, "pull", "--data", str(root))
    assert code == 0 and "delete quarantine/s05-v1/K7Q2MD.zip from the bucket" in out


def test_the_bucket_can_be_named(monkeypatch, capsys, tmp_path, env):
    seen = []

    def bucket(method, url, headers):
        seen.append(url)
        return Bucket({})(method, url, headers)

    use(monkeypatch, bucket)
    assert tkh(capsys, "pull", "--bucket", "other-bucket", "--data", str(tmp_path / "d"))[0] == 0
    assert all("/other-bucket" in u for u in seen)
