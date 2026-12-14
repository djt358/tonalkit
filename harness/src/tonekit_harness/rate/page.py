"""The rater page: one self-contained HTML file, as the review page is (ruling R117), but sent to
someone else, so it carries only what `batch` puts in it. Its clips sit beside it in `clips/`."""

from __future__ import annotations

import html
import re
from importlib import resources

from ..review.page import _data_block, content_security_policy


def _asset(name: str) -> str:
    return resources.files(__package__).joinpath("assets", name).read_text(encoding="utf-8")


def render(data: dict) -> str:
    script, style = _asset("rate.js"), _asset("rate.css")
    replacements = {
        "{{CSP}}": html.escape(content_security_policy(script, style), quote=True),
        "{{STYLE}}": style,
        "{{DATA}}": _data_block(data),
        "{{SCRIPT}}": script,
    }
    return re.sub(r"\{\{[A-Z]+\}\}", lambda m: replacements[m.group(0)], _asset("rate.html"))
