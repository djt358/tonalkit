"""The one module of the harness that opens a connection (R71's reviewed exception, ruling R135):
an HTTPS GET to an R2 account endpoint, redirects refused. It sends no body, so nothing on this
machine can leave through it; what it fetches is the team's own bucket."""

from __future__ import annotations

import re
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from .errors import PullError

R2_HOST = re.compile(r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com")
TIMEOUT_S = 120
MAX_BODY = 41 * 1024 * 1024  # over the 40 MiB bundle cap: a longer answer is refused, not buffered


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes


Transport = Callable[[str, str, Mapping[str, str]], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: PLR0913 (urllib's signature)
        return None  # the 3xx comes back as an HTTPError: a status, not a request to another host


def _check(method: str, url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise PullError(f"refusing {url!r}: only https is allowed")
    if method != "GET":
        raise PullError(f"refusing {method}: a pull only ever sends GET")
    if not R2_HOST.fullmatch(parts.netloc):
        raise PullError(f"refusing host {parts.netloc!r}: only <account>.r2.cloudflarestorage.com")


def urllib_get(method: str, url: str, headers: Mapping[str, str]) -> Response:
    _check(method, url)
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, method="GET", headers=dict(headers))
    try:
        with opener.open(request, timeout=TIMEOUT_S) as r:
            status, body = r.status, r.read(MAX_BODY + 1)
    except HTTPError as e:
        return Response(e.code, e.read(64 * 1024) or b"")
    except (URLError, OSError) as e:
        raise PullError(f"cannot reach {urlsplit(url).netloc}: {e}") from e
    if len(body) > MAX_BODY:
        raise PullError(f"{urlsplit(url).path}: the answer is over {MAX_BODY} bytes; refused")
    return Response(status, body)
