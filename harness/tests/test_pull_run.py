"""`pull`: the bucket's kit bundles land in the data root's inbox/, checked byte for byte, written
atomically; then, if asked, each goes through `tkh intake` and leaves the inbox once it is in (R135)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from urllib.parse import parse_qsl, unquote, urlsplit

import pytest
from intake_support import kit_bundle, options

from tonekit_harness.contracts.registry import PurgeRecord
from tonekit_harness.intake.purge_log import append_purge_record
from tonekit_harness.pull.r2 import R2, ENV_ACCESS, ENV_ACCOUNT, ENV_SECRET, PullError, R2Config
from tonekit_harness.pull.run import intake_pulled, pull
from tonekit_harness.pull.transport import Response

ACCOUNT = "0123456789abcdef0123456789abcdef"
ENV = {ENV_ACCOUNT: ACCOUNT, ENV_ACCESS: "AKID", ENV_SECRET: "secret"}
NOW = datetime(2026, 12, 14, 6, tzinfo=UTC)


class Bucket:
    """An R2 bucket as its S3 API answers GETs: a listing per prefix, and objects by key."""

    def __init__(self, objects: dict[str, bytes], etags: dict[str, str] | None = None, corrupt: set[str] = frozenset()):
        self.objects, self.etags, self.corrupt = objects, etags or {}, corrupt
        self.gets: list[str] = []

    def __call__(self, method, url, headers):
        assert method == "GET" and "Authorization" in headers
        parts = urlsplit(url)
        path = unquote(parts.path).split("/", 2)
        if len(path) == 2:
            prefix = dict(parse_qsl(parts.query))["prefix"]
            rows = "".join(
                f"<Contents><Key>{k}</Key><ETag>\"{self.etags.get(k, hashlib.md5(v).hexdigest())}\"</ETag>"
                f"<Size>{len(v)}</Size></Contents>"
                for k, v in sorted(self.objects.items()) if k.startswith(prefix)
            )  # fmt: skip
            return Response(200, f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>".encode())
        key = path[2]
        self.gets.append(key)
        body = self.objects[key]
        return Response(200, body[:-1] + b"X" if key in self.corrupt else body)


def r2(bucket):
    return R2(R2Config.from_env(ENV), bucket, clock=lambda: NOW)


@pytest.fixture
def root(tmp_path):
    return tmp_path / "data"


def zip_bytes(tmp_path, code):
    return kit_bundle(tmp_path / f"src-{code}", code).read_bytes()


def test_new_bundles_land_in_the_inbox_under_the_kits_name(tmp_path, root):
    a, b = zip_bytes(tmp_path, "K7Q2MD"), zip_bytes(tmp_path, "ABC234")
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": a, "inbox/s05-v1/ABC234.zip": b})
    out = pull(root, r2(bucket))
    assert (root / "inbox" / "tonalkit-s05-v1-K7Q2MD.zip").read_bytes() == a
    assert (root / "inbox" / "tonalkit-s05-v1-ABC234.zip").read_bytes() == b
    assert sorted(p.name for p in out.fetched) == ["tonalkit-s05-v1-ABC234.zip", "tonalkit-s05-v1-K7Q2MD.zip"]
    assert sorted(p.name for p in (root / "inbox").iterdir()) == sorted(p.name for p in out.fetched)  # no temp left


def test_a_second_pull_fetches_nothing(tmp_path, root):
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": zip_bytes(tmp_path, "K7Q2MD")})
    pull(root, r2(bucket))
    bucket.gets.clear()
    out = pull(root, r2(bucket))
    assert bucket.gets == [] and out.fetched == []
    assert [s.action for s in out.steps] == ["pulled"]
    assert [p.name for p in out.waiting] == ["tonalkit-s05-v1-K7Q2MD.zip"]


def test_dry_run_lists_and_writes_nothing(tmp_path, root):
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": zip_bytes(tmp_path, "K7Q2MD")})
    out = pull(root, r2(bucket), dry_run=True)
    assert [s.action for s in out.steps] == ["fetch"] and bucket.gets == [] and not root.exists()


def test_bytes_that_do_not_match_the_etag_are_refused_and_nothing_is_kept(tmp_path, root):
    key = "quarantine/s05-v1/K7Q2MD.zip"
    bucket = Bucket({key: zip_bytes(tmp_path, "K7Q2MD")}, corrupt={key})
    out = pull(root, r2(bucket))
    assert out.fetched == [] and [k for k, _ in out.failed] == [key] and "MD5" in out.failed[0][1]
    assert not (root / "inbox").exists() or not any((root / "inbox").iterdir())


def test_a_multipart_etag_checks_the_size_only(tmp_path, root):
    key = "quarantine/s05-v1/K7Q2MD.zip"
    bucket = Bucket({key: zip_bytes(tmp_path, "K7Q2MD")}, etags={key: "abc-2"})
    assert len(pull(root, r2(bucket)).fetched) == 1


def test_one_failure_does_not_stop_the_others(tmp_path, root):
    bad, good = "quarantine/s05-v1/K7Q2MD.zip", "quarantine/s05-v1/ABC234.zip"
    bucket = Bucket({bad: zip_bytes(tmp_path, "K7Q2MD"), good: zip_bytes(tmp_path, "ABC234")}, corrupt={bad})
    out = pull(root, r2(bucket))
    assert [p.name for p in out.fetched] == ["tonalkit-s05-v1-ABC234.zip"] and [k for k, _ in out.failed] == [bad]


def test_a_purged_session_is_not_fetched(tmp_path, root):
    append_purge_record(root, PurgeRecord(session="K7Q2MD", purged_at=NOW, files_removed=1, corpora=[]))
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": zip_bytes(tmp_path, "K7Q2MD")})
    out = pull(root, r2(bucket))
    assert bucket.gets == [] and [s.action for s in out.steps] == ["purged"]


def test_a_session_already_taken_in_is_not_fetched(tmp_path, root):
    from tonekit_harness.intake.run import intake_bundle

    data = zip_bytes(tmp_path, "K7Q2MD")
    intake_bundle(kit_bundle(tmp_path / "local", "K7Q2MD"), options(root))
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": data})
    out = pull(root, r2(bucket))
    assert bucket.gets == [] and [s.action for s in out.steps] == ["taken_in"]
    assert "volunteers-s05-v1" in out.steps[0].note


def test_a_listing_error_writes_nothing(root):
    def broken(method, url, headers):
        return Response(403, b"<Error><Code>AccessDenied</Code></Error>")

    with pytest.raises(PullError, match="AccessDenied"):
        pull(root, R2(R2Config.from_env(ENV), broken, clock=lambda: NOW))
    assert not root.exists()


def test_intake_takes_each_in_and_empties_the_inbox(tmp_path, root):
    bucket = Bucket({
        "quarantine/s05-v1/K7Q2MD.zip": zip_bytes(tmp_path, "K7Q2MD"),
        "quarantine/s05-v1/ABC234.zip": zip_bytes(tmp_path, "ABC234"),
    })  # fmt: skip
    out = pull(root, r2(bucket))
    done = intake_pulled(out.fetched + out.waiting, options(root))
    assert sorted(r.code for r in done.results) == ["ABC234", "K7Q2MD"] and done.refused == []
    assert list((root / "inbox").iterdir()) == []
    assert [s.action for s in pull(root, r2(bucket)).steps] == ["taken_in", "taken_in"]


def test_a_refused_bundle_stays_in_the_inbox_with_the_reason(tmp_path, root):
    bucket = Bucket({"quarantine/s05-v1/K7Q2MD.zip": b"PK\x05\x06" + b"\0" * 18})  # an empty zip
    out = pull(root, r2(bucket))
    done = intake_pulled(out.fetched, options(root))
    assert done.results == [] and [p.name for p, _ in done.refused] == ["tonalkit-s05-v1-K7Q2MD.zip"]
    assert (root / "inbox" / "tonalkit-s05-v1-K7Q2MD.zip").exists()


def test_a_refetch_replaces_a_bundle_not_yet_taken_in(tmp_path, root):
    key = "quarantine/s05-v1/K7Q2MD.zip"
    first = zip_bytes(tmp_path, "K7Q2MD")
    pull(root, r2(Bucket({key: first})))
    second = kit_bundle(tmp_path / "again", "K7Q2MD", cards=["g01-c", "g01-e"]).read_bytes()
    out = pull(root, r2(Bucket({key: second})))
    assert [s.action for s in out.steps] == ["refetch"]
    assert (root / "inbox" / "tonalkit-s05-v1-K7Q2MD.zip").read_bytes() == second


def test_purge_removes_a_pulled_bundle_from_the_inbox(tmp_path, root):
    from tonekit_harness.intake.purge import purge_session
    from tonekit_harness.repo import repo_root

    pull(root, r2(Bucket({"quarantine/s05-v1/K7Q2MD.zip": zip_bytes(tmp_path, "K7Q2MD")})))
    o = purge_session(root, "K7Q2MD", repo=repo_root(), cache_dir=tmp_path / "cache")
    assert o is not None and o.inbox == 1 and list((root / "inbox").iterdir()) == []
