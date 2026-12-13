# tonalkit.tech

The developer page (`/`) and the live demo (`/demo`). Static output, no framework, no
third-party anything at runtime: TypeScript bundled by bun, checked by biome. The one third-party
package, highlight.js (BSD-3-Clause), runs at build time only: it colours the developer page's
code blocks into class-tagged spans, so no highlighter script ships and the CSP is unchanged.

The demo records a word with the recording kit's capture modules (`kit/app/capture.js`,
`resample.js`, `silence.js`, `browser.js`, imported, not copied), sends 16 kHz mono PCM to a Web
Worker, and the worker alone loads the WASM engine (`/engine/tonalkit_wasm.js`), runs `analyze`
and `explain` against the card's tones and its language's bundled pack (`packs/cmn`, `yue`, `yor`,
`eng`: `build.ts` bakes every one into the worker), and returns the
`tonalkit.explain.v1` JSON the page draws. Audio never leaves the browser.

## Layout

| Path | What |
|---|---|
| `src/engine/` | The Explanation types and validation, the request, the worker and its client, the dev-only fake engine |
| `src/audio/` | The recorder (kit capture, resample to 16 kHz, silence check) and the sample WAV reader |
| `src/readout/` | Scales, advice text, chart annotations, the SVG readout and its animation, chip text |
| `src/demo/` | Cards, copy, the state machine, push to talk (`ptt.ts`), the page controller |
| `src/build/` | Build-time helpers: syntax highlighting for the developer page |
| `src/pages/` | `index.html`, `demo.html`, `style.css` |
| `../fixtures/spoken-413.explain.json` | The engine's Explanation for 一杯水 (the repo fixture; the tests and the dev fake engine import it, no copy here) |
| `public/` | `_headers` (CSP and policies), the favicon, `samples/` |
| `tests/` | `bun test`: the pure modules, the worker client, the build |
| `e2e/e2e.py` | Headless Chromium with the fixture as the microphone |
| `dev.ts` | `bun run dev`: build, then serve `dist/` locally with `_headers` |
| `wrangler.jsonc` | The Cloudflare Worker: static assets from `dist/`, no script, the tonalkit.tech and www custom domains |

## Local dev

```sh
bun install
bun run dev                                          # fake engine, http://localhost:8000
scripts/build-wasm.sh /tmp/engine --target web       # from the repo root: the real engine
ENGINE_DIR=/tmp/engine bun run dev                   # the real engine
```

`bun run dev` builds once and serves `dist/` with the CSP and policies from `public/_headers`,
routing `/demo` to `demo.html` as Cloudflare does. Rerun it after a change. The microphone works on
`localhost` without HTTPS.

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

`scripts/ci/site.sh` runs all of this on the real engine, as CI's `site` job does: it builds the
WASM module, checks that exact module against the shared fixture
(`crates/tonalkit-wasm/tests/parity.test.mjs`), runs `bunx biome ci`, `tsc`, `bun test` and the
e2e, and leaves the release build in `dist/`. Locally, `SITE_PYTHON` names a Python with
Playwright (`scripts/ci-local.sh site`).

## Deploy

`.github/workflows/site.yml` deploys on every push to `main` that touches the site, the engine
(`crates/`, `third_party/`, `Cargo.lock`), the packs, the kit's capture modules or the fixtures,
and on demand (Actions > site > Run workflow). It runs `scripts/ci/site.sh` with the pinned
wasm-opt (`scripts/install-binaryen.sh`), so what deploys is the optimised module that passed the
parity test and the e2e, then `wrangler deploy` from `site/` with
`cloudflare/wrangler-action`. Without the two secrets below the deploy step is skipped with a
notice and the run stays green.

`wrangler.jsonc` makes a Worker named `tonalkit-site` with static assets only (no script), and
attaches `tonalkit.tech` and `www.tonalkit.tech` as Custom Domains. By hand, from `site/` after a release build:

```sh
bunx wrangler@4.173.1 deploy --dry-run      # checks the config and lists the files
bunx wrangler@4.173.1 deploy                # needs CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID
```

### One-time Cloudflare setup (DJ)

1. **Put tonalkit.tech on Cloudflare.** Dashboard > Add a domain > `tonalkit.tech` (Free plan),
   then at the .tech registrar replace the nameservers with the two Cloudflare gives. Wait until
   the zone shows Active. The zone must be in the same account the deploy uses: the Custom Domain
   in `wrangler.jsonc` fails to attach otherwise. Both hostnames, the apex and `www`, need this
   zone: each is a Custom Domain in it. If an `A`, `AAAA` or `CNAME` record for either already
   exists, delete it first; each Custom Domain creates its own.
2. **Make an API token.** My Profile > API Tokens > Create Token > Custom token, with:
   - Account > Workers Scripts > Edit
   - Zone > Workers Routes > Edit, for the zone `tonalkit.tech` (this covers Custom Domains)
   - Zone > Zone > Read, for `tonalkit.tech`

   The "Edit Cloudflare Workers" template has all of these and more; the custom token is narrower.
3. **Add two repository secrets.** GitHub > Settings > Secrets and variables > Actions > New
   repository secret:
   - `CLOUDFLARE_API_TOKEN`: the token from step 2
   - `CLOUDFLARE_ACCOUNT_ID`: the Account ID from the dashboard's Workers & Pages overview (right
     column) or the zone's Overview page
4. **Deploy.** Actions > site > Run workflow on `main` (a run from any other branch builds and
   tests but never deploys). The first deploy creates the `tonalkit-site` Worker and both Custom
   Domains, and Cloudflare issues the certificates (usually a few minutes). Then check
   `https://tonalkit.tech/demo` and `https://www.tonalkit.tech/demo`: "Try a sample" gives three
   chips, and the response headers carry the CSP.

`workers_dev` is off: the site answers on tonalkit.tech and www.tonalkit.tech only, and a deploy needs no `workers.dev`
subdomain on the account. So until the zone from step 1 is active, a deploy fails at the Custom
Domain step.
