"""AWS Signature Version 4 for R2's S3 API (ruling R135). Pure: no clock, no network. Standard
library only, so pulling adds no dependency that could see a recording."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

ALGORITHM = "AWS4-HMAC-SHA256"
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~")


@dataclass(frozen=True)
class Credentials:
    access_key: str
    secret_key: str = field(repr=False)


def quote(text: str, *, path: bool) -> str:
    """RFC 3986 percent-encoding of UTF-8, as SigV4 wants it; `/` is kept in a path."""
    keep = _UNRESERVED | {"/"} if path else _UNRESERVED
    return "".join(chr(b) if chr(b) in keep else f"%{b:02X}" for b in text.encode("utf-8"))


def canonical_query(params: Iterable[tuple[str, str]]) -> str:
    pairs = sorted((quote(k, path=False), quote(v, path=False)) for k, v in params)
    return "&".join(f"{k}={v}" for k, v in pairs)


def _headers(headers: Mapping[str, str]) -> list[tuple[str, str]]:
    return sorted((k.strip().lower(), " ".join(v.strip().split())) for k, v in headers.items())


def canonical_request(
    method: str, path: str, query: Iterable[tuple[str, str]], headers: Mapping[str, str], payload_sha256: str
) -> str:
    """`path` is already the encoded path (S3 does not encode it twice)."""
    hs = _headers(headers)
    return "\n".join([
        method,
        path,
        canonical_query(query),
        "".join(f"{k}:{v}\n" for k, v in hs),
        ";".join(k for k, _ in hs),
        payload_sha256,
    ])  # fmt: skip


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def signing_key(secret: str, date: str, region: str, service: str) -> bytes:
    k = _hmac(f"AWS4{secret}".encode(), date)
    for part in (region, service, "aws4_request"):
        k = _hmac(k, part)
    return k


def authorization(
    method: str,
    path: str,
    query: Iterable[tuple[str, str]],
    headers: Mapping[str, str],
    payload_sha256: str,
    creds: Credentials,
    *,
    region: str,
    service: str,
    when: datetime,
) -> str:
    """The Authorization header for a request whose signed headers are exactly `headers` (which
    must hold `host` and the `x-amz-date` of `when`)."""
    if when.tzinfo is None or when.utcoffset() != UTC.utcoffset(None):
        raise ValueError("the signing time must be an aware datetime in UTC")
    stamp, date = when.strftime("%Y%m%dT%H%M%SZ"), when.strftime("%Y%m%d")
    scope = f"{date}/{region}/{service}/aws4_request"
    request = canonical_request(method, path, list(query), headers, payload_sha256)
    to_sign = "\n".join([ALGORITHM, stamp, scope, hashlib.sha256(request.encode("utf-8")).hexdigest()])
    signature = hmac.new(signing_key(creds.secret_key, date, region, service), to_sign.encode("utf-8"),
                         hashlib.sha256).hexdigest()  # fmt: skip
    signed = ";".join(k for k, _ in _headers(headers))
    return f"{ALGORITHM} Credential={creds.access_key}/{scope}, SignedHeaders={signed}, Signature={signature}"
