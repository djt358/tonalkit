"""Listing and reading the volunteer bucket through R2's S3 API (ruling R135): signed GETs and
nothing else. The credentials come from the environment and are never printed; the token DJ makes
for this needs Object Read only, on this one bucket."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .errors import PullError
from .sigv4 import EMPTY_SHA256, Credentials, authorization, canonical_query, quote
from .transport import Response, Transport

__all__ = ["PullError", "R2", "R2Config", "Listed", "parse_listing"]

ENV_ACCOUNT = "TONALKIT_R2_ACCOUNT_ID"
ENV_ACCESS = "TONALKIT_R2_ACCESS_KEY_ID"
ENV_SECRET = "TONALKIT_R2_SECRET_ACCESS_KEY"
DEFAULT_BUCKET = "tonalkit-volunteer-uploads"
MAX_OBJECT_BYTES = 40 * 1024 * 1024  # the upload Worker's cap (R131)
MAX_PAGES = 1000  # 1000 keys a page: a million objects, far past any real bucket
_ACCOUNT = re.compile(r"[0-9a-f]{32}")
_BUCKET = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")


@dataclass(frozen=True)
class Listed:
    key: str
    etag: str  # without its quotes; the hex MD5 of the bytes for a single-part upload
    size: int


@dataclass(frozen=True)
class Listing:
    objects: list[Listed]
    next_token: str | None


@dataclass(frozen=True)
class R2Config:
    account_id: str
    bucket: str
    creds: Credentials = field(repr=False)

    @property
    def endpoint(self) -> str:
        return f"{self.account_id}.r2.cloudflarestorage.com"

    @classmethod
    def from_env(cls, env: Mapping[str, str], *, bucket: str = DEFAULT_BUCKET) -> R2Config:
        missing = [k for k in (ENV_ACCOUNT, ENV_ACCESS, ENV_SECRET) if not env.get(k)]
        if missing:
            raise PullError(
                f"set {', '.join(missing)} (an R2 API token with Object Read only, on {bucket}); "
                "nothing was fetched"
            )
        account = env[ENV_ACCOUNT]
        if not _ACCOUNT.fullmatch(account):
            raise PullError(f"{ENV_ACCOUNT} must be the 32-character lower-case hex account id")
        if not _BUCKET.fullmatch(bucket):
            raise PullError(f"bucket {bucket!r} is not an R2 bucket name")
        return cls(account, bucket, Credentials(env[ENV_ACCESS], env[ENV_SECRET]))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml(body: bytes, what: str) -> ET.Element:
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise PullError(f"the {what} declares entities, which S3 never sends; refused")
    try:
        return ET.fromstring(body)
    except ET.ParseError as e:
        raise PullError(f"the {what} is not XML: {e}") from e


def _child(el: ET.Element, name: str) -> str | None:
    for c in el:
        if _local(c.tag) == name:
            return c.text or ""
    return None


def parse_listing(body: bytes) -> Listing:
    """A ListObjectsV2 page."""
    root = _xml(body, "listing")
    objects = []
    for c in root:
        if _local(c.tag) != "Contents":
            continue
        key, etag, size = _child(c, "Key"), _child(c, "ETag"), _child(c, "Size")
        if not key or etag is None or size is None or not size.isdigit():
            raise PullError(f"the listing has an entry with no key, etag or size: {key!r} size {size!r}")
        objects.append(Listed(key, etag.strip('"'), int(size)))
    truncated = (_child(root, "IsTruncated") or "false").strip() == "true"
    token = _child(root, "NextContinuationToken")
    if truncated and not token:
        raise PullError("the listing says there is more but gives no continuation token")
    return Listing(objects, token if truncated else None)


def _error(status: int, body: bytes) -> PullError:
    code = None
    try:
        code = _child(_xml(body, "error"), "Code")
    except PullError:
        pass
    return PullError(f"R2 answered {status}" + (f" ({code})" if code else ""))


class R2:
    def __init__(self, cfg: R2Config, transport: Transport, *, clock: Callable[[], datetime] | None = None):
        self.cfg = cfg
        self.transport = transport
        self.clock = clock or (lambda: datetime.now(UTC))

    def _get(self, path: str, query: list[tuple[str, str]]) -> Response:
        when = self.clock()
        headers = {
            "host": self.cfg.endpoint,
            "x-amz-content-sha256": EMPTY_SHA256,
            "x-amz-date": when.strftime("%Y%m%dT%H%M%SZ"),
        }
        auth = authorization("GET", path, query, headers, EMPTY_SHA256, self.cfg.creds, region="auto",
                             service="s3", when=when)  # fmt: skip
        qs = canonical_query(query)
        url = f"https://{self.cfg.endpoint}{path}" + (f"?{qs}" if qs else "")
        sent = {k: v for k, v in headers.items() if k != "host"} | {"Authorization": auth}
        r = self.transport("GET", url, sent)
        if r.status != 200:
            raise _error(r.status, r.body)
        return r

    def list(self, prefix: str) -> list[Listed]:
        """Every object under `prefix`, following continuation tokens."""
        out: list[Listed] = []
        token = None
        for _ in range(MAX_PAGES):
            query = [("list-type", "2"), ("prefix", prefix)] + ([("continuation-token", token)] if token else [])
            page = parse_listing(self._get(f"/{self.cfg.bucket}", query).body)
            out.extend(page.objects)
            token = page.next_token
            if token is None:
                return out
        raise PullError(f"the listing of {prefix!r} ran past {MAX_PAGES} pages; refused")

    def get(self, key: str, *, size: int | None = None) -> bytes:
        """An object's bytes. With the listed `size`, an object over the cap is refused before it is
        fetched, and a body of any other length is refused."""
        if size is not None and size > MAX_OBJECT_BYTES:
            raise PullError(f"{key}: {size} bytes is too large for a kit bundle (cap {MAX_OBJECT_BYTES})")
        body = self._get(f"/{self.cfg.bucket}/{quote(key, path=True)}", []).body
        if size is not None and len(body) != size:
            raise PullError(f"{key}: got {len(body)} bytes but the listing says {size}")
        return body


def md5_hex(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()
