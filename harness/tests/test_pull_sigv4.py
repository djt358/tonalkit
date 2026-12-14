"""AWS Signature Version 4, as R2's S3 API checks it (ruling R135): stdlib only, pinned to AWS's
published worked example and to an S3-style GET."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tonekit_harness.pull.sigv4 import (
    EMPTY_SHA256,
    Credentials,
    authorization,
    canonical_query,
    canonical_request,
    quote,
    signing_key,
)

AWS = Credentials("AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY")
WHEN = datetime(2015, 8, 30, 12, 36, tzinfo=UTC)
IAM_HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
    "Host": "iam.amazonaws.com",
    "X-Amz-Date": "20150830T123600Z",
}
IAM_QUERY = [("Action", "ListUsers"), ("Version", "2010-05-08")]


def test_the_empty_payload_hash():
    assert EMPTY_SHA256 == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_aws_worked_example_canonical_request():
    """docs.aws.amazon.com, "Create a canonical request" (IAM ListUsers, 2015-08-30)."""
    assert canonical_request("GET", "/", IAM_QUERY, IAM_HEADERS, EMPTY_SHA256) == (
        "GET\n/\nAction=ListUsers&Version=2010-05-08\n"
        "content-type:application/x-www-form-urlencoded; charset=utf-8\n"
        "host:iam.amazonaws.com\nx-amz-date:20150830T123600Z\n\n"
        "content-type;host;x-amz-date\n" + EMPTY_SHA256
    )


def test_aws_worked_example_signing_key():
    key = signing_key(AWS.secret_key, "20150830", "us-east-1", "iam")
    assert key.hex() == "c4afb1cc5771d871763a393e44b703571b55cc28424d1a5e86da6ed3c154a4b9"


def test_aws_worked_example_signature():
    auth = authorization("GET", "/", IAM_QUERY, IAM_HEADERS, EMPTY_SHA256, AWS, region="us-east-1", service="iam", when=WHEN)
    assert auth == (
        "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/iam/aws4_request, "
        "SignedHeaders=content-type;host;x-amz-date, "
        "Signature=5d672d79c15b13162d9279b0855cfba6789a8edb4c82c400e06b5924a6f2b5d7"
    )


def test_an_s3_get_matches_botocore():
    """Pinned from botocore 1.x's S3SigV4Auth for the same request (cross-checked once by hand, not a
    test dependency)."""
    creds = Credentials("AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY")
    headers = {
        "host": "0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com",
        "x-amz-content-sha256": EMPTY_SHA256,
        "x-amz-date": "20261214T060000Z",
    }
    query = [("list-type", "2"), ("prefix", "quarantine/")]
    auth = authorization(
        "GET", "/tonalkit-volunteer-uploads", query, headers, EMPTY_SHA256, creds, region="auto", service="s3",
        when=datetime(2026, 12, 14, 6, tzinfo=UTC),
    )  # fmt: skip
    assert auth.startswith(
        "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261214/auto/s3/aws4_request, "
        "SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature="
    )
    assert auth.endswith(BOTOCORE_S3_SIGNATURE)


BOTOCORE_S3_SIGNATURE = "26c4120fc3ee71d7bfe80842f6b93e7e06a40e18129785217868b369a2670f7e"


@pytest.mark.parametrize(
    ("raw", "path_safe", "want"),
    [
        ("quarantine/s05-v1/K7Q2MD.zip", True, "quarantine/s05-v1/K7Q2MD.zip"),
        ("quarantine/", False, "quarantine%2F"),
        ("a b+c=d~e_f.g-h", False, "a%20b%2Bc%3Dd~e_f.g-h"),
        ("ü", False, "%C3%BC"),
    ],
)
def test_quote_is_rfc3986_unreserved(raw, path_safe, want):
    assert quote(raw, path=path_safe) == want


def test_query_is_sorted_by_encoded_key_then_value():
    assert canonical_query([("prefix", "q/"), ("list-type", "2"), ("continuation-token", "a+b/=")]) == (
        "continuation-token=a%2Bb%2F%3D&list-type=2&prefix=q%2F"
    )


def test_header_values_are_trimmed_and_names_lowered():
    text = canonical_request("GET", "/", [], {" X-Amz-Date ": "  20261214T060000Z  ", "Host": "h"}, EMPTY_SHA256)
    assert "host:h\nx-amz-date:20261214T060000Z\n\nhost;x-amz-date\n" in text


def test_a_naive_time_is_refused():
    with pytest.raises(ValueError, match="UTC"):
        authorization("GET", "/", [], {"host": "h"}, EMPTY_SHA256, AWS, region="auto", service="s3",
                      when=datetime(2026, 12, 14))  # fmt: skip


def test_the_secret_never_appears_in_the_header():
    auth = authorization("GET", "/", [], {"host": "h"}, EMPTY_SHA256, AWS, region="auto", service="s3", when=WHEN)
    assert AWS.secret_key not in auth


def test_credentials_hide_the_secret_in_repr():
    assert AWS.secret_key not in repr(AWS)
