# tonalkit.tech

The developer page (`/`) and the live demo (`/demo`). Static output, no framework, no
third-party anything: TypeScript bundled by bun, checked by biome.

The demo records a word with the recording kit's capture modules (`kit/app/capture.js`,
`resample.js`, `silence.js`, `browser.js`, imported, not copied), sends 16 kHz mono PCM to a Web
Worker, and the worker alone loads the WASM engine (`/engine/tonalkit_wasm.js`), runs `analyze`
and `explain` against the card's tones and the bundled Mandarin pack, and returns the
`tonalkit.explain.v1` JSON the page draws. Audio never leaves the browser.

## Layout

| Path | What |
|---|---|
| `src/engine/` | The Explanation types and validation, the request, the worker and its client, the dev-only fake engine |
| `src/audio/` | The recorder (kit capture, resample to 16 kHz, silence check) and the sample WAV reader |
| `src/readout/` | Scales, advice text, chart annotations, the SVG readout and its animation, chip text |
| `src/demo/` | Cards, copy, the state machine, the page controller |
| `src/pages/` | `index.html`, `demo.html`, `style.css` |
| `../fixtures/spoken-413.explain.json` | The engine's Explanation for 一杯水 (the repo fixture; the tests and the dev fake engine import it, no copy here) |
| `public/` | `_headers` (CSP and policies), the favicon, `samples/` |
| `tests/` | `bun test`: the pure modules, the worker client, the build |
| `e2e/e2e.py` | Headless Chromium with the fixture as the microphone |

## Build

```sh
bun install
ENGINE_DIR=/path/to/build-wasm-output bun build.ts      # release: site/dist/
TONALKIT_FAKE_ENGINE=1 bun build.ts                     # dev: canned results, the page says so
```

`ENGINE_DIR` is `scripts/build-wasm.sh`'s output directory (`tonalkit_wasm.js` and
`tonalkit_wasm_bg.wasm`). Without it the build refuses, unless `TONALKIT_FAKE_ENGINE=1`. In a dev
build, `/demo?fake=good|advice|not-measured` picks the canned result.

## Check

```sh
bun test
bunx biome check . && bunx tsc --noEmit
pip install -r e2e/requirements.txt && python3 e2e/e2e.py          # dev fake engine
ENGINE_DIR=/path/to/build-wasm-output python3 e2e/e2e.py           # the real engine
python3 e2e/e2e.py --shots /tmp/shots                              # plus screenshots of each state
```

The e2e builds the site, serves it with the headers from `public/_headers`, and fails on any
request to another origin, any CSP violation, any page error, and any axe-core WCAG 2.1 AA
finding. Set `CHROMIUM_EXECUTABLE` to use a Chromium other than Playwright's own.
