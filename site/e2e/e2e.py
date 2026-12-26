#!/usr/bin/env python3
"""tonalkit.tech end to end in headless Chromium, with the shared fixture as the microphone.

Builds the site (the real engine when ENGINE_DIR is set, otherwise the dev fake engine), serves
it with the headers from public/_headers, and checks:
- "Try a sample" renders one chip per syllable (3 for 一杯水) and the live region reads it;
- the fake microphone renders a result: a take with a pause stops on silence, one with no pause
  stops at the 4 s cap, and Space starts a take;
- push to talk: holding Space or the mouse on Record records, letting go stops;
- the demo fits one screen at desktop, tablet and phone sizes, before and after a result;
- a take with nothing in it says it couldn't hear anything and offers the sample;
- a refused microphone and an in-app browser explain and offer the sample, which works;
- reduced motion: the result appears with no animation running;
- every request goes to the test server, nothing breaks the CSP, no page errors.
With --shots DIR it also saves screenshots of each state at 390x844 and 1280x800.

Needs Python 3 with playwright, numpy and scipy (site/e2e/requirements.txt) and bun. Set
CHROMIUM_EXECUTABLE to use a Chromium other than Playwright's own. Audio stays in a temp dir.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from playwright.sync_api import expect, sync_playwright
from scipy.signal import resample_poly

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
FIXTURE = ROOT / "fixtures" / "spoken-413.wav"
MIC_RATE = 48000
REAL = bool(os.environ.get("ENGINE_DIR"))
WECHAT_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.49(0x18003137) NetType/WIFI Language/zh_CN"
)
VIEWPORTS = [(390, 844), (1280, 800)]
DENY = "navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('denied', 'NotAllowedError'); };"
# Records CSP violations, and can hold back the worker's replies (to photograph "analysing").
GUARD = """
(() => {
  window.__csp = [];
  document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  window.__holdWorker = 0;
  const W = window.Worker;
  window.Worker = class extends W {
    set onmessage(f) { super.onmessage = (e) => setTimeout(() => f(e), window.__holdWorker); }
    get onmessage() { return super.onmessage; }
  };
})();
"""
# Notes every Audio the page makes and whether the page paused it.
AUDIO_SPY = """
(() => {
  window.__audios = [];
  const A = window.Audio;
  window.Audio = function (...args) { const a = new A(...args); window.__audios.push(a); return a; };
  const pause = HTMLMediaElement.prototype.pause;
  HTMLMediaElement.prototype.pause = function () { this.__pausedByPage = true; return pause.call(this); };
})();
"""


def read_fixture() -> np.ndarray:
    data = FIXTURE.read_bytes()
    pos, fmt = 12, None
    while pos + 8 <= len(data):
        chunk, size = data[pos : pos + 4], struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = data[pos + 8 : pos + 8 + size]
        if chunk == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif chunk == b"data":
            assert fmt and fmt[1] == 1 and fmt[2] == 16000 and fmt[5] == 32, fmt
            return np.frombuffer(body, dtype="<f4").astype(np.float64)
        pos += 8 + size + (size & 1)
    raise ValueError("fixture has no data chunk")


def write_mic(path: Path, x16k: np.ndarray) -> None:
    """16 kHz floats -> what --use-file-for-fake-audio-capture reads: 48 kHz PCM16 mono, with a
    -60 dBFS noise floor. Chromium loops the file."""
    x = resample_poly(x16k, 3, 1)
    x = x + np.random.default_rng(413).normal(0, 10 ** (-60 / 20), len(x))
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(MIC_RATE)
        w.writeframes(pcm.tobytes())


def mics(tmp: Path) -> dict[str, Path]:
    speech = read_fixture()
    gap = lambda s: np.zeros(int(s * 16000))  # noqa: E731
    out = {
        # speech, then 1.2 s of quiet: whenever a take starts, it hears speech and then 0.8 s of
        # quiet well before the 4 s cap.
        "pausing": np.concatenate([speech, gap(1.2)]),
        # speech with only 0.25 s gaps: never 0.8 s of quiet, so only the cap stops it.
        "talking": np.concatenate([speech, gap(0.25)]),
        # the room and nothing else.
        "quiet": gap(2.0),
    }
    paths = {}
    for name, x in out.items():
        paths[name] = tmp / f"mic-{name}.wav"
        write_mic(paths[name], x)
    return paths


def path_matches(pattern: str, path: str) -> bool:
    head, star, tail = pattern.partition("*")
    if not star:
        return path == pattern
    return path.startswith(head) and path.endswith(tail) and len(path) >= len(head) + len(tail)


def headers(rules: str, path: str) -> dict[str, str]:
    """The headers a built _headers gives `path`, as Cloudflare applies them (dev.ts headersFor):
    every matching rule in order, values for one name joined, `! Name` detaching earlier ones."""
    out: dict[str, str] = {}
    applies = False
    for line in rules.splitlines():
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        if not line[:1].isspace():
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
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm", ".js": "text/javascript"}

        def log_message(self, *args):
            pass

        def end_headers(self):
            for k, v in headers(rules, urlsplit(self.path).path).items():
                self.send_header(k, v)
            super().end_headers()

        def send_head(self):
            # /demo -> demo.html, as Cloudflare's static assets do; a directory (/contribute,
            # /contribute/) is left to the base class, which redirects to the slash and serves
            # its index.html.
            path = urlsplit(self.path).path
            last = path.rsplit("/", 1)[-1]
            if last and "." not in last and not (directory / path.lstrip("/")).is_dir():
                self.path = path + ".html"
            return super().send_head()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(directory)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def origin(url: str) -> str | None:
    if url.startswith(("data:", "blob:")):
        return None
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


class Run:
    def __init__(self, browser, base: str, problems: list[str]):
        self.browser, self.base, self.problems = browser, base, problems

    def page(self, *, before: str = "", viewport=(1280, 800), scheme="light", **options):
        context = self.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, color_scheme=scheme, **options)
        if before:
            context.add_init_script(before)
        context.add_init_script(GUARD)
        server = origin(self.base)
        context.on("request", lambda r: origin(r.url) not in (None, server) and self.problems.append(f"request to another origin: {r.url}"))
        page = context.new_page()
        page.on("pageerror", lambda e: self.problems.append(f"page error: {e}"))
        page.on("console", lambda m: m.type == "error" and self.problems.append(f"console: {m.text}"))
        page.on("response", lambda r: r.status >= 400 and self.problems.append(f"HTTP {r.status}: {r.url}"))
        return page

    def clean(self, page) -> None:
        csp = page.evaluate("window.__csp")
        if csp:
            self.problems.append(f"CSP violations: {csp}")
        if REAL and page.locator(".dev-banner").count():
            self.problems.append("release build shows the dev banner")
        # The page itself never fetches the engine: only the worker does.
        names = page.evaluate("performance.getEntriesByType('resource').map((e) => e.name)")
        if any("tonalkit_wasm" in n for n in names):
            self.problems.append("the page (not the worker) loaded the engine")
        page.context.close()


def choose(page, card_id: str) -> None:
    page.locator(f"input[value='{card_id}']").check(force=True)


def measured_chips_have_a_meter(run: Run, page, where: str) -> None:
    """Every measured syllable shows a score: a meter, even when no one tone stood out, and then
    its word rates the shape, never a "match" the heard line would contradict."""
    chips = page.locator("#chips > li:not(.not-measured)")
    for i in range(chips.count()):
        chip = chips.nth(i)
        text = chip.inner_text()
        if chip.locator(".meter-row").count() != 1:
            run.problems.append(f"{where}: measured chip {i} has no meter: {text!r}")
        if "Not clearly one tone" in text and "match" in text.lower():
            run.problems.append(f"{where}: contradictory copy: {text!r}")


def sample_path(run: Run) -> None:
    page = run.page(before=AUDIO_SPY)
    page.goto(run.base + "/demo")
    # The page opens on 一杯水, the card with the sample.
    expect(page.locator("#card-hanzi")).to_have_text("一杯水")
    expect(page.locator("input[value='yi-bei-shui']")).to_be_checked()
    page.click("#sample")
    expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
    expect(page.locator("#card-hanzi")).to_have_text("一杯水")
    expect(page.locator("#announcer")).to_contain_text("Result for 一杯水.")
    expect(page.locator("#result-note")).to_have_text("A synthetic voice saying this card.")
    expect(page.locator("#record-label")).to_have_text("Record again")
    measured_chips_have_a_meter(run, page, "sample")
    # Recording stops the sample playing, so the mic doesn't hear it.
    page.click("#record")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    paused = page.evaluate("window.__audios.map((a) => a.__pausedByPage === true)")
    if paused != [True]:
        run.problems.append(f"the sample was not paused when recording started: {paused}")
    run.clean(page)


def mic_path(run: Run, expect_stop: str) -> None:
    page = run.page()
    page.goto(run.base + "/demo")
    choose(page, "yi-bei-shui")
    page.click("#record")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    expect(page.locator("#record-label")).to_have_text("Stop")
    expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
    expect(page.locator("body")).to_have_attribute("data-stop", expect_stop)
    expect(page.locator("#chips > li")).not_to_have_count(0)
    # The fixture's voice through the fake mic: the engine measures at least one syllable.
    expect(page.locator("#chips > li:not(.not-measured)")).not_to_have_count(0)
    measured_chips_have_a_meter(run, page, f"mic ({expect_stop})")
    run.clean(page)


def space_and_tap_stop(run: Run) -> None:
    page = run.page()
    page.goto(run.base + "/demo")
    page.locator("h1").click()
    page.keyboard.press("Space")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    page.wait_for_timeout(600)
    page.keyboard.press("Space")
    expect(page.locator("body")).to_have_attribute("data-stop", "tap")
    expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
    run.clean(page)


def space_hold_to_talk(run: Run) -> None:
    """Push to talk: hold Space to record, let go to stop."""
    page = run.page()
    page.goto(run.base + "/demo")
    page.locator("h1").click()
    page.keyboard.down(" ")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    expect(page.locator("#record-label")).to_have_text("Release to stop")
    page.wait_for_timeout(800)
    page.keyboard.up(" ")
    expect(page.locator("body")).to_have_attribute("data-stop", "tap")
    expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
    run.clean(page)


def space_on_record_button(run: Run) -> None:
    """Space with focus on the record button talks too, and never toggles twice (its own click)."""
    page = run.page()
    page.goto(run.base + "/demo")
    page.focus("#record")
    page.keyboard.press(" ")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    page.wait_for_timeout(400)
    expect(page.locator("body")).to_have_attribute("data-phase", "recording")
    run.clean(page)


def mouse_hold_to_talk(run: Run) -> None:
    """Push to talk with the mouse: press and hold Record, release to stop."""
    page = run.page()
    page.goto(run.base + "/demo")
    page.hover("#record")
    page.mouse.down()
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    expect(page.locator("#record-label")).to_have_text("Release to stop")
    page.wait_for_timeout(800)
    page.mouse.up()
    expect(page.locator("body")).to_have_attribute("data-stop", "tap")
    expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
    run.clean(page)


def pick(page, lang: str, tier: str) -> None:
    page.locator(f"input[name='lang'][value='{lang}']").check(force=True)
    page.locator(f"input[name='tier'][value='{tier}']").check(force=True)


def one_screen(run: Run) -> None:
    """The demo fits one screen, locked: no scrolling, the record button in view and clear of the
    cards, before and after a result, and with each language's longest (hard) cards."""
    fits = """() => {
      const r = document.getElementById("record").getBoundingClientRect();
      const chart = document.getElementById("readout").getBoundingClientRect();
      const cards = document.querySelector(".card-list").getBoundingClientRect();
      const overlap = r.top < cards.bottom && r.bottom > cards.top && r.left < cards.right && r.right > cards.left;
      return { scroll: document.documentElement.scrollHeight - innerHeight, top: r.top, bottom: r.bottom - innerHeight, chart: chart.height, overlap, cardsBottom: cards.bottom };
    }"""

    def check(page, where: str) -> None:
        m = page.evaluate(fits)
        if m["scroll"] > 0:
            run.problems.append(f"{where}: scrolls by {m['scroll']}px")
        if m["top"] < 0 or m["bottom"] > 0:
            run.problems.append(f"{where}: the record button is off screen")
        if m["overlap"]:
            run.problems.append(f"{where}: the record button covers the cards (record top {m['top']:.0f}px, cards bottom {m['cardsBottom']:.0f}px)")
        if m["chart"] < 140:
            run.problems.append(f"{where}: the chart is only {m['chart']:.0f}px tall")

    for viewport in ((1280, 800), (1440, 900), (1024, 768), (768, 1024), (390, 844)):
        page = run.page(viewport=viewport, has_touch=viewport[0] < 800)
        page.goto(run.base + "/demo")
        size = f"{viewport[0]}x{viewport[1]}"
        for state in ("idle", "result"):
            if state == "result":
                page.click("#sample")
                expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
                settle(page)
            check(page, f"demo {size} {state}")
        for lang in ("cmn", "yue", "yor", "eng"):
            pick(page, lang, "hard")
            check(page, f"demo {size} {lang} hard")
        run.clean(page)


def languages_and_tiers(run: Run) -> None:
    """The language and level tabs pick the cards; a take on a Yoruba card is graded in Yoruba."""
    page = run.page()
    page.goto(run.base + "/demo")
    expect(page.locator("input[name='lang'][value='cmn']")).to_be_checked()
    expect(page.locator("input[name='tier'][value='medium']")).to_be_checked()
    pick(page, "yue", "easy")
    expect(page.locator(".card-list .card-option")).to_have_count(6)
    expect(page.locator("#card-hanzi")).to_have_text("詩")
    expect(page.locator("#card-hanzi")).to_have_attribute("lang", "yue-Hant-HK")
    expect(page.locator(".target-tone")).to_have_text(["Tone 1, high level"])
    pick(page, "eng", "hard")
    expect(page.locator("body")).to_have_attribute("data-tier", "hard")
    expect(page.locator("#lang-note")).to_contain_text("weakest")
    expect(page.locator(".target")).to_have_count(9)
    pick(page, "yor", "medium")
    choose(page, "yor-oko-ml")
    expect(page.locator("#card-hanzi")).to_have_text("ọkọ̀")
    page.click("#record")
    expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
    expect(page.locator("#announcer")).to_contain_text("Result for ọkọ̀.")
    expect(page.locator("#announcer")).to_contain_text("Mid tone")
    expect(page.locator("#announcer")).to_contain_text("Low tone")
    # The sample is Mandarin: asking for it from another language goes back to 一杯水.
    page.click("#sample")
    expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
    expect(page.locator("input[name='lang'][value='cmn']")).to_be_checked()
    expect(page.locator("#card-hanzi")).to_have_text("一杯水")
    run.clean(page)


def space_after_card_click(run: Run) -> None:
    """The natural flow: click a card (focus lands on its radio), then Space starts a take."""
    page = run.page()
    page.goto(run.base + "/demo")
    page.locator("input[value='yi-bei-shui']").locator("xpath=..").click()
    expect(page.locator("input[value='yi-bei-shui']")).to_be_focused()
    page.keyboard.press("Space")
    expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
    expect(page.locator("input[value='yi-bei-shui']")).to_be_checked()
    run.clean(page)


def quiet_take(run: Run) -> None:
    page = run.page()
    page.goto(run.base + "/demo")
    page.click("#record")
    expect(page.locator("body")).to_have_attribute("data-error", "quiet", timeout=10_000)
    expect(page.locator("#error-text")).to_contain_text("Couldn't hear anything")
    expect(page.locator("#error-sample")).to_be_visible()
    expect(page.locator("#chips > li")).to_have_count(0)
    run.clean(page)


def denied(run: Run) -> None:
    page = run.page(before=DENY)
    page.goto(run.base + "/demo")
    page.click("#record")
    expect(page.locator("#error-text")).to_have_text(
        "Microphone access is off for this site. Allow it in your browser settings, or try a sample."
    )
    page.click("#error-sample")
    expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
    run.clean(page)


def in_app(run: Run) -> None:
    page = run.page(user_agent=WECHAT_UA)
    page.goto(run.base + "/demo")
    expect(page.locator("#error-text")).to_contain_text("built-in browser can't record")
    expect(page.locator("#record")).to_be_hidden()
    page.click("#error-sample")
    expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
    run.clean(page)


def reduced_motion(run: Run) -> None:
    page = run.page(reduced_motion="reduce")
    page.goto(run.base + "/demo")
    page.click("#sample")
    expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
    running = page.evaluate("document.getAnimations().length")
    if running:
        run.problems.append(f"reduced motion: {running} animations running")
    run.clean(page)


def developer_page(run: Run) -> None:
    page = run.page()
    page.goto(run.base + "/")
    expect(page.locator("h1")).to_have_text("Lexical tone, measured on-device.")
    # Code is highlighted at build time; the language tabs switch with no script.
    expect(page.locator(".pane-rust .hljs-keyword").first).to_be_visible()
    expect(page.locator(".pane-python")).to_be_hidden()
    page.click("label[for='tab-python']")
    expect(page.locator(".pane-python")).to_be_visible()
    expect(page.locator(".pane-rust")).to_be_hidden()
    page.click("text=Try the live demo")
    expect(page.locator("h1")).to_have_text("Say a word. See its tone.")
    run.clean(page)


def contribute(run: Run) -> None:
    """The volunteer kit at /contribute/ (R130): linked from the landing page, served under its own
    CSP (blob: audio for playback, nothing off the site), and it starts at the welcome screen."""
    page = run.page(viewport=(390, 844))
    page.goto(run.base + "/")
    page.click("text=Lend us your voice")
    expect(page).to_have_url(re.compile(r"/contribute/app/\?deck=s05-v1$"))
    expect(page.locator("#screen-welcome")).to_be_visible(timeout=15_000)
    expect(page.locator("#dev-banner")).to_be_hidden()
    expect(page.locator("#error-banner")).to_be_hidden()
    page.click("#welcome-start")
    expect(page.locator("#consent-text")).to_contain_text("What will never happen")
    expect(page.locator("#consent-agree")).to_be_visible()
    # Playback of a take is a blob: URL: the header CSP must allow it, as the kit's meta does.
    loaded = page.evaluate(
        """async () => {
          const b = new Uint8Array(44 + 3200); const v = new DataView(b.buffer);
          const s = (o, t) => [...t].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
          s(0, "RIFF"); v.setUint32(4, 36 + 3200, true); s(8, "WAVEfmt "); v.setUint32(16, 16, true);
          v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true);
          v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
          s(36, "data"); v.setUint32(40, 3200, true);
          const a = new Audio(URL.createObjectURL(new Blob([b], { type: "audio/wav" })));
          return await new Promise((r) => { a.onloadedmetadata = () => r(true); a.onerror = () => r(false); });
        }"""
    )
    if not loaded:
        run.problems.append("contribute: a blob: take can't be loaded for playback")
    response = page.request.get(run.base + "/contribute/app/")
    csp = response.headers.get("content-security-policy", "")
    if "media-src 'self' blob:" not in csp or "wasm-unsafe-eval" in csp or "frame-ancestors 'none'" not in csp:
        run.problems.append(f"contribute: unexpected CSP {csp!r}")
    if response.headers.get("x-robots-tag") != "noindex, nofollow":
        run.problems.append("contribute: not marked noindex")
    run.clean(page)


AXE = SITE / "node_modules" / "axe-core" / "axe.min.js"


def axe_scan(run: Run) -> None:
    """axe-core's WCAG 2.1 AA rules on each page and state (skipped if axe-core isn't installed).
    The scan runs in a context that bypasses the CSP, since axe is injected inline."""
    if not AXE.exists():
        print("  axe-core not installed: a11y scan skipped (bun install in site/)")
        return
    for path, action in (("/", None), ("/demo", None), ("/demo", "sample"), ("/demo?fake=not-measured", "record")):
        for scheme in ("light", "dark"):
            page = run.page(scheme=scheme, bypass_csp=True)
            page.goto(run.base + path)
            if action == "sample":
                page.click("#sample")
                expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
                settle(page)
            elif action == "record" and not REAL:
                page.click("#record")
                expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
                page.wait_for_timeout(600)
                page.click("#record")
                expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
                settle(page)
            page.add_script_tag(path=str(AXE))
            result = page.evaluate(
                "axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'] })"
            )
            for v in result["violations"]:
                nodes = ", ".join(n["target"][0] if isinstance(n["target"][0], str) else str(n["target"]) for n in v["nodes"][:4])
                run.problems.append(f"axe {path} {action or ''} {scheme}: {v['id']} ({v['impact']}): {nodes}")
            page.context.close()


def settle(page) -> None:
    """Wait until every animation (readout and card glyph) has finished, so shots show the resting state."""
    # Poll with evaluate: wait_for_function's string eval is blocked by the page's CSP.
    for _ in range(75):
        if page.evaluate("() => document.getAnimations().every(a => a.playState === 'finished')"):
            break
        page.wait_for_timeout(200)
    else:
        raise AssertionError("animations did not settle within 15 s")
    page.wait_for_timeout(200)


def shots(run: Run, mic: str, out: Path) -> None:
    """Every state at both sizes, light at 1280 and dark at 390 (and the other way round for idle)."""
    out.mkdir(parents=True, exist_ok=True)
    for w, h in VIEWPORTS:
        tag = f"{w}x{h}"
        for scheme in ("light", "dark"):
            page = run.page(viewport=(w, h), scheme=scheme)
            page.goto(run.base + "/demo")
            page.wait_for_timeout(400)
            page.screenshot(path=out / f"idle-{tag}-{scheme}.png", full_page=True)
            page.context.close()
        scheme = "light" if w > 500 else "dark"

        if mic == "talking":
            page = run.page(viewport=(w, h), scheme=scheme)
            page.goto(run.base + "/demo")
            choose(page, "yi-bei-shui")
            page.evaluate("window.__holdWorker = 4000")
            page.click("#record")
            expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
            page.wait_for_timeout(1500)
            page.locator(".controls").scroll_into_view_if_needed()
            page.screenshot(path=out / f"recording-{tag}.png")
            expect(page.locator("body")).to_have_attribute("data-phase", "analysing", timeout=10_000)
            page.wait_for_timeout(800)
            page.screenshot(path=out / f"analysing-{tag}.png")
            page.context.close()

        if not REAL and mic == "talking":
            # advice on a two-syllable card: one-syllable cards show no level advice.
            for scenario, card in (("good", "ma2"), ("advice", "shui-guo"), ("not-measured", "bu-dui")):
                page = run.page(viewport=(w, h), scheme=scheme)
                page.goto(run.base + f"/demo?fake={scenario}")
                choose(page, card)
                page.click("#record")
                expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
                page.wait_for_timeout(900)
                page.click("#record")
                expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
                settle(page)
                page.screenshot(path=out / f"result-{scenario}-{tag}.png", full_page=True)
                page.context.close()

        if mic == "pausing":
            # A take of the fixture's voice through the mic, then a second in the same page (its
            # register rolled from the first).
            page = run.page(viewport=(w, h), scheme=scheme)
            page.goto(run.base + "/demo")
            for take in (1, 2):
                page.click("#record")
                expect(page.locator("body")).to_have_attribute("data-phase", "recording", timeout=10_000)
                expect(page.locator("body")).to_have_attribute("data-phase", "result", timeout=30_000)
                settle(page)
                page.screenshot(path=out / f"result-mic-take{take}-{tag}.png", full_page=True)
            page.context.close()

        if mic == "talking":
            page = run.page(viewport=(w, h), scheme=scheme)
            page.goto(run.base + "/demo")
            page.click("#sample")
            expect(page.locator("#chips > li")).to_have_count(3, timeout=30_000)
            settle(page)
            page.screenshot(path=out / f"result-sample-{tag}.png", full_page=True)
            page.context.close()

            page = run.page(viewport=(w, h), scheme=scheme, before=DENY)
            page.goto(run.base + "/demo")
            page.click("#record")
            expect(page.locator("#error")).to_be_visible()
            page.locator(".controls").scroll_into_view_if_needed()
            page.screenshot(path=out / f"mic-denied-{tag}.png")
            page.context.close()

            page = run.page(viewport=(w, h), scheme=scheme)
            page.goto(run.base + "/")
            page.screenshot(path=out / f"home-{tag}.png", full_page=True)
            page.context.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shots", type=Path, help="also save screenshots of each state here")
    args = parser.parse_args()
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="tonalkit-e2e-") as t:
        tmp = Path(t)
        site = tmp / "dist"
        env = {**os.environ, "OUT": str(site)}
        if not REAL:
            env["TONALKIT_FAKE_ENGINE"] = "1"
        bun = shutil.which("bun") or str(Path.home() / ".bun/bin/bun")
        subprocess.run([bun, "build.ts"], cwd=SITE, env=env, check=True, capture_output=True)
        server = serve(site)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        mic_files = mics(tmp)
        executable = os.environ.get("CHROMIUM_EXECUTABLE") or None
        print(f"engine: {'real (ENGINE_DIR)' if REAL else 'dev fake'}")
        try:
            with sync_playwright() as p:
                for mic in ("pausing", "talking", "quiet"):
                    browser = p.chromium.launch(
                        executable_path=executable,
                        args=[
                            "--use-fake-ui-for-media-stream",
                            "--use-fake-device-for-media-stream",
                            f"--use-file-for-fake-audio-capture={mic_files[mic]}",
                            "--autoplay-policy=no-user-gesture-required",
                        ],
                    )
                    run = Run(browser, base, problems)
                    checks = {
                        "pausing": [lambda: mic_path(run, "silence"), lambda: sample_path(run), lambda: space_and_tap_stop(run), lambda: space_after_card_click(run), lambda: languages_and_tiers(run)],
                        "talking": [lambda: mic_path(run, "cap"), lambda: denied(run), lambda: in_app(run),
                                    lambda: reduced_motion(run), lambda: developer_page(run), lambda: contribute(run), lambda: axe_scan(run),
                                    lambda: space_hold_to_talk(run), lambda: mouse_hold_to_talk(run),
                                    lambda: space_on_record_button(run), lambda: one_screen(run)],
                        "quiet": [lambda: quiet_take(run)],
                    }[mic]
                    for check in checks:
                        check()
                    if args.shots:
                        shots(run, mic, args.shots)
                    browser.close()
        finally:
            server.shutdown()
    if problems:
        print("FAIL")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("e2e: OK" + (f" (screenshots in {args.shots})" if args.shots else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
