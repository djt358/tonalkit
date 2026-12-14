"""The one place the harness opens a connection (R71's reviewed exception for R135): HTTPS GETs only."""

from __future__ import annotations

import pytest

from tonekit_harness.pull import transport
from tonekit_harness.pull.r2 import PullError


@pytest.mark.parametrize("url", ["http://x.r2.cloudflarestorage.com/b", "file:///etc/passwd", "ftp://h/x", "//h/x"])
def test_only_https_is_allowed(url):
    with pytest.raises(PullError, match="https"):
        transport.urllib_get("GET", url, {})


@pytest.mark.parametrize("method", ["PUT", "POST", "DELETE", "HEAD", "get"])
def test_only_get_is_allowed(method):
    with pytest.raises(PullError, match="GET"):
        transport.urllib_get(method, "https://x.r2.cloudflarestorage.com/b", {})


@pytest.mark.parametrize("host", ["evil.com", "r2.cloudflarestorage.com.evil.com", "x.r2.cloudflarestorage.com:444"])
def test_only_r2_hosts_are_allowed(host):
    with pytest.raises(PullError, match="r2.cloudflarestorage.com"):
        transport.urllib_get("GET", f"https://{host}/b", {})
