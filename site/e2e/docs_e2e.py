#!/usr/bin/env python3
"""tonalkit.tech/docs end to end in headless Chromium.

Builds the site (dev fake engine: the docs don't use the engine), serves dist/ as Workers static
assets would (directory pages, and every _headers rule in file order, so the docs get their own
CSP from the /docs/* block build.ts appends), then crawls every docs page reachable from /docs/
and checks, on each:
- no CSP violation, page error, console error, HTTP error, or request to another origin;
- every same-origin link resolves (docs pages, /demo, assets);
- axe-core's WCAG 2.1 AA rules pass, in light and dark;
and that search (Pagefind, WebAssembly under the docs' CSP), the quickstart's language tabs and the
theme switch work.

Needs Python 3 with playwright (site/e2e/requirements.txt) and bun. Set CHROMIUM_EXECUTABLE to use
a Chromium other than Playwright's own.
"""

from __future__ import annotations

import functools
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import expect, sync_playwright

SITE = Path(__file__).resolve().parent.parent
AXE = SITE / "node_modules" / "axe-core" / "axe.min.js"
GUARD = """
(() => {
  window.__csp = [];
  document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
})();
"""


def path_matches(pattern: str, path: str) -> bool:
    """A _headers URL pattern with at most one * splat (dev.ts pathMatches)."""
    head, star, tail = pattern.partition("*")
    if not star:
        return path == pattern
    return re.fullmatch(re.escape(head) + ".*" + re.escape(tail), path) is not None


def headers_for(text: str, path: str) -> dict[str, str]:
    """Every matching _headers rule in file order; `! Name` detaches (dev.ts headersFor)."""
    out: dict[str, str] = {}
    applies = False
    for line in text.splitlines():
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        if not line[0].isspace():
            applies = path_matches(t, path)
            continue
        if not applies:
            continue
        if t.startswith("! "):
            out.pop(t[2:].strip(), None)
            continue
        name, _, value = t.partition(":")
        name, value = name.strip(), value.strip()
        out[name] = f"{out[name]}, {value}" if name in out else value
    return out


def serve(directory: Path) -> http.server.ThreadingHTTPServer:
    rules = (directory / "_headers").read_text()

    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {
            **http.server.SimpleHTTPRequestHandler.extensions_map,
            ".wasm": "application/wasm",
            ".js": "text/javascript",
            ".pagefind": "application/octet-stream",
            ".pf_meta": "application/octet-stream",
            ".pf_fragment": "application/octet-stream",
            ".pf_index": "application/octet-stream",
        }

        def log_message(self, *args):
            pass

        def end_headers(self):
            for k, v in headers_for(rules, urlsplit(self.path).path).items():
                self.send_header(k, v)
            super().end_headers()

        def send_head(self):
            path = urlsplit(self.path).path
            last = path.rsplit("/", 1)[-1]
            if path not in ("/", "") and not path.endswith("/") and "." not in last:
                # /demo -> demo.html; /docs/status -> /docs/status/ (index.html), as Cloudflare does.
                if (directory / (path.lstrip("/") + ".html")).is_file():
                    self.path = path + ".html"
                else:
                    self.path = path + "/"
            return super().send_head()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(directory)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Run:
    def __init__(self, browser, base: str):
        self.browser, self.base, self.problems = browser, base, []
        self.origin = f"{urlsplit(base).scheme}://{urlsplit(base).netloc}"

    def page(self, scheme: str = "light", bypass_csp: bool = False):
        context = self.browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme=scheme, bypass_csp=bypass_csp)
        context.add_init_script(GUARD)

        def on_request(r):
            if not r.url.startswith(("data:", "blob:")) and not r.url.startswith(self.origin):
                self.problems.append(f"request to another origin: {r.url}")

        context.on("request", on_request)
        page = context.new_page()
        # axe constructs clones of custom elements, whose constructors then find no children: that
        # error is axe's, not the page's.
        page.on("pageerror", lambda e: "axe.min.js" not in (e.stack or "") and self.problems.append(f"page error on {page.url}: {e}"))
        page.on("console", lambda m: m.type == "error" and self.problems.append(f"console on {page.url}: {m.text}"))
        page.on("response", lambda r: r.status >= 400 and self.problems.append(f"HTTP {r.status}: {r.url}"))
        return page

    def clean(self, page, where: str) -> None:
        csp = page.evaluate("window.__csp")
        if csp:
            self.problems.append(f"CSP violations on {where}: {csp}")
        page.context.close()


def crawl(run: Run) -> list[str]:
    """Every docs page reachable from /docs/, checked as it loads. Returns their paths."""
    seen: set[str] = set()
    todo = ["/docs/"]
    others: set[str] = set()
    page = run.page()
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        page.goto(run.base + path)
        expect(page.locator("h1").first).to_be_visible()
        csp = page.evaluate("window.__csp")
        if csp:
            run.problems.append(f"CSP violations on {path}: {csp}")
        for href in page.eval_on_selector_all("a[href]", "els => els.map((a) => a.href)"):
            url, _ = urldefrag(href)
            if not url.startswith(run.origin):
                continue
            p = urlsplit(url).path
            if p.startswith("/docs/") and not re.search(r"\.[a-z0-9]+$", p):
                if p not in seen:
                    todo.append(p)
            else:
                others.add(p)
    run.clean(page, "crawl")
    req = run.browser.new_context().request
    for p in sorted(others):
        status = req.get(run.base + p).status
        if status >= 400:
            run.problems.append(f"broken link to {p}: HTTP {status}")
    return sorted(seen)


def search(run: Run) -> None:
    page = run.page()
    page.goto(run.base + "/docs/")
    page.click("site-search button[data-open-modal]")
    page.fill("site-search input", "register")
    results = page.locator("site-search .pagefind-ui__result-link")
    expect(results.first).to_be_visible(timeout=15_000)
    if not results.filter(has_text="Grade a word").count():
        run.problems.append("search for 'register' does not find Grade a word")
    run.clean(page, "search")


def tabs_and_theme(run: Run) -> None:
    page = run.page()
    page.goto(run.base + "/docs/quickstart/")
    expect(page.locator("starlight-tabs").first).to_be_visible()
    page.get_by_role("tab", name="Python").first.click()
    expect(page.get_by_role("tabpanel").filter(has_text="tonalkit_py").first).to_be_visible()
    page.select_option("starlight-theme-select select", "dark")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.select_option("starlight-theme-select select", "light")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    run.clean(page, "quickstart tabs and theme")


def axe_scan(run: Run, paths: list[str]) -> None:
    """axe-core's WCAG 2.1 AA rules on every docs page, light and dark. axe is injected inline, so
    this context bypasses the CSP (the crawl checks the CSP)."""
    if not AXE.exists():
        run.problems.append("axe-core not installed (bun install in site/)")
        return
    for scheme in ("light", "dark"):
        page = run.page(scheme=scheme, bypass_csp=True)
        for path in paths:
            page.goto(run.base + path)
            # Expressive Code makes overflowing code blocks focusable once it has measured them.
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(300)
            page.add_script_tag(path=str(AXE))
            result = page.evaluate("axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'] })")
            for v in result["violations"]:
                nodes = ", ".join(str(n["target"][0]) for n in v["nodes"][:4])
                run.problems.append(f"axe {path} {scheme}: {v['id']} ({v['impact']}): {nodes}")
        page.context.close()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tonalkit-docs-e2e-") as t:
        site = Path(t) / "dist"
        env = {**os.environ, "OUT": str(site), "TONALKIT_FAKE_ENGINE": "1"}
        env.pop("ENGINE_DIR", None)
        bun = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
        subprocess.run([bun, "build.ts"], cwd=SITE, env=env, check=True, capture_output=True)
        server = serve(site)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_EXECUTABLE") or None)
                run = Run(browser, base)
                paths = crawl(run)
                if len(paths) < 12:
                    run.problems.append(f"only {len(paths)} docs pages reachable from /docs/: {paths}")
                search(run)
                tabs_and_theme(run)
                axe_scan(run, paths)
                browser.close()
        finally:
            server.shutdown()
    if run.problems:
        print("FAIL")
        for problem in dict.fromkeys(run.problems):
            print(f"  {problem}")
        return 1
    print(f"docs e2e: OK ({len(paths)} pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
