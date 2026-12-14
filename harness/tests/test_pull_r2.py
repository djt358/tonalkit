"""The R2 client behind `tkh pull` (R135): configuration from the environment, signed GETs only,
ListObjectsV2 pages followed to the end, and every failure a `PullError` that never shows the secret."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

import pytest

from tonekit_harness.pull.r2 import (
    DEFAULT_BUCKET,
    ENV_ACCESS,
    ENV_ACCOUNT,
    ENV_SECRET,
    MAX_OBJECT_BYTES,
    Listed,
    PullError,
    R2,
    R2Config,
    parse_listing,
)
from tonekit_harness.pull.transport import Response

ACCOUNT = "0123456789abcdef0123456789abcdef"
ENV = {ENV_ACCOUNT: ACCOUNT, ENV_ACCESS: "AKIDEXAMPLE", ENV_SECRET: "s3cr3t-value-never-shown"}
NOW = datetime(2026, 12, 14, 6, tzinfo=UTC)
NS = 'xmlns="http://s3.amazonaws.com/doc/2006-03-01/"'


def page(objects, *, truncated=False, token=None):
    body = "".join(
        f"<Contents><Key>{k}</Key><ETag>&quot;{e}&quot;</ETag><Size>{s}</Size></Contents>" for k, e, s in objects
    )
    more = f"<IsTruncated>{'true' if truncated else 'false'}</IsTruncated>"
    if token:
        more += f"<NextContinuationToken>{token}</NextContinuationToken>"
    return f'<?xml version="1.0" encoding="UTF-8"?><ListBucketResult {NS}>{more}{body}</ListBucketResult>'.encode()


class Fake:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers):
        self.calls.append((method, url, dict(headers)))
        return self.responses.pop(0)


def client(fake):
    return R2(R2Config.from_env(ENV), fake, clock=lambda: NOW)


def test_config_from_env_with_the_default_bucket():
    cfg = R2Config.from_env(ENV)
    assert (cfg.account_id, cfg.bucket, cfg.creds.access_key) == (ACCOUNT, DEFAULT_BUCKET, "AKIDEXAMPLE")
    assert DEFAULT_BUCKET == "tonalkit-volunteer-uploads"
    assert cfg.endpoint == f"{ACCOUNT}.r2.cloudflarestorage.com"
    assert "s3cr3t" not in repr(cfg)


def test_missing_settings_are_all_named_and_no_value_is_echoed():
    with pytest.raises(PullError) as e:
        R2Config.from_env({ENV_SECRET: "s3cr3t-value-never-shown"})
    assert ENV_ACCOUNT in str(e.value) and ENV_ACCESS in str(e.value) and "s3cr3t" not in str(e.value)


@pytest.mark.parametrize("account", ["", "not-hex", ACCOUNT + "0", "0123456789ABCDEF0123456789ABCDEF", "x.evil.com/"])
def test_an_account_id_that_is_not_32_hex_is_refused(account):
    with pytest.raises(PullError, match=ENV_ACCOUNT):
        R2Config.from_env({**ENV, ENV_ACCOUNT: account})


@pytest.mark.parametrize("bucket", ["", "UPPER", "a", "has/slash", "-dash-first", "x" * 64])
def test_a_bad_bucket_name_is_refused(bucket):
    with pytest.raises(PullError, match="bucket"):
        R2Config.from_env(ENV, bucket=bucket)


def test_listing_follows_every_page_and_signs_each_get():
    fake = Fake([
        Response(200, page([("quarantine/s05-v1/K7Q2MD.zip", "a" * 32, 10)], truncated=True, token="t+/=1")),
        Response(200, page([("quarantine/s05-v1/ABC234.zip", "b" * 32, 20)])),
    ])  # fmt: skip
    got = client(fake).list("quarantine/")
    assert got == [Listed("quarantine/s05-v1/K7Q2MD.zip", "a" * 32, 10), Listed("quarantine/s05-v1/ABC234.zip", "b" * 32, 20)]
    (m1, u1, h1), (m2, u2, h2) = fake.calls
    assert m1 == m2 == "GET"
    assert urlsplit(u1).netloc == f"{ACCOUNT}.r2.cloudflarestorage.com" and urlsplit(u1).scheme == "https"
    assert urlsplit(u1).path == f"/{DEFAULT_BUCKET}"
    assert dict(parse_qsl(urlsplit(u1).query)) == {"list-type": "2", "prefix": "quarantine/"}
    assert dict(parse_qsl(urlsplit(u2).query)) == {"list-type": "2", "prefix": "quarantine/", "continuation-token": "t+/=1"}
    for h in (h1, h2):
        assert h["x-amz-date"] == "20261214T060000Z"
        assert h["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261214/auto/s3/aws4_request")
        assert "s3cr3t" not in str(h)


def test_get_fetches_the_object_bytes_by_its_encoded_path():
    fake = Fake([Response(200, b"PK\x03\x04zip")])
    assert client(fake).get("quarantine/s05-v1/K7Q2MD.zip") == b"PK\x03\x04zip"
    method, url, _ = fake.calls[0]
    assert method == "GET" and urlsplit(url).path == f"/{DEFAULT_BUCKET}/quarantine/s05-v1/K7Q2MD.zip"


@pytest.mark.parametrize("status", [400, 403, 404, 500, 503])
def test_an_error_status_is_a_pull_error_with_the_s3_code(status):
    body = b"<?xml version='1.0'?><Error><Code>AccessDenied</Code><Message>no</Message></Error>"
    with pytest.raises(PullError, match=rf"{status}.*AccessDenied"):
        client(Fake([Response(status, body)])).list("quarantine/")


def test_an_error_body_that_is_not_xml_still_gives_the_status():
    with pytest.raises(PullError, match="502"):
        client(Fake([Response(502, b"<html>bad gateway")])).get("k")


def test_a_listing_that_will_not_parse_is_refused():
    with pytest.raises(PullError, match="listing"):
        parse_listing(b"not xml")


def test_a_truncated_listing_without_a_token_is_refused():
    with pytest.raises(PullError, match="token"):
        parse_listing(page([], truncated=True))


@pytest.mark.parametrize("size", ["-1", "x", ""])
def test_a_listing_with_a_bad_size_is_refused(size):
    xml = f"<ListBucketResult {NS}><IsTruncated>false</IsTruncated><Contents><Key>k</Key><ETag>e</ETag><Size>{size}</Size></Contents></ListBucketResult>"
    with pytest.raises(PullError, match="size"):
        parse_listing(xml.encode())


def test_etag_quotes_are_stripped_and_an_empty_listing_is_empty():
    assert parse_listing(page([("k", "abc", 1)])).objects == [Listed("k", "abc", 1)]
    assert parse_listing(page([])).objects == []


def test_a_listing_with_an_entity_declaration_is_refused():
    """A DOCTYPE is never in an S3 listing; refusing it keeps entity expansion out."""
    xml = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ListBucketResult><IsTruncated>false</IsTruncated></ListBucketResult>'
    with pytest.raises(PullError, match="listing"):
        parse_listing(xml)


def test_an_object_over_the_cap_is_refused_before_download():
    fake = Fake([])
    with pytest.raises(PullError, match="too large"):
        client(fake).get("k", size=MAX_OBJECT_BYTES + 1)
    assert fake.calls == []


def test_a_body_longer_than_listed_is_refused():
    with pytest.raises(PullError, match="bytes"):
        client(Fake([Response(200, b"12345")])).get("k", size=4)


def test_the_page_count_is_bounded():
    """A server that never stops truncating cannot loop forever."""
    fake = Fake([Response(200, page([], truncated=True, token="again"))] * 1001)
    with pytest.raises(PullError, match="pages"):
        client(fake).list("quarantine/")
