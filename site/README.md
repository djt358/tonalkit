# tonalkit.tech

The developer page (`/`), the live demo (`/demo`) and the docs (`/docs`). Static output, no
third-party anything at runtime. The page and the demo are TypeScript bundled by bun, checked by
biome, with no framework. The one third-party package they use, highlight.js (BSD-3-Clause), runs
at build time only: it colours the developer page's code blocks into class-tagged spans, so no
highlighter script ships and the CSP is unchanged. The docs are [Astro](https://astro.build) +
[Starlight](https://starlight.astro.build), built into `dist/docs` by the same `bun build.ts`.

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
| `src/upload/`, `src/worker.ts` | The one Worker route, `POST /contribute/upload`: bundle checks and the handler that stores a volunteer's bundle in R2 (R131) |
| `src/contribute/` | The `/contribute/*` headers block for the volunteer kit (R130) |
| `src/build/` | Build-time helpers: syntax highlighting for the developer page |
| `src/pages/` | `index.html`, `demo.html`, `style.css` |
| `../fixtures/spoken-413.explain.json` | The engine's Explanation for 一杯水 (the repo fixture; the tests and the dev fake engine import it, no copy here) |
| `public/` | `_headers` (CSP and policies), the favicon, `samples/` |
| `tests/` | `bun test`: the pure modules, the worker client, the build |
| `e2e/e2e.py` | Headless Chromium with the fixture as the microphone |
| `docs/` | The docs: `astro.config.mjs` (sidebar, base `/docs`), pages in `src/content/docs/` (Markdown and MDX) |
| `docs.ts`, `src/docs/csp.ts` | Builds the docs into `dist/docs` and appends their `/docs/*` headers to `dist/_headers` |
| `e2e/docs_e2e.py` | Headless Chromium over every docs page: CSP, links, search, tabs, axe |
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

## Docs

Pages are Markdown or MDX in `docs/src/content/docs/`; the sidebar is in `docs/astro.config.mjs`
(the Guides, Bindings and Reference groups list their folders, ordered by each page's
`sidebar.order`). The Rust quickstart is `crates/tonalkit/examples/grade_word.rs` itself, so CI
compiles what the docs show. `bun run dev` serves them at http://localhost:8000/docs/ after a full
build; `bunx astro dev --root docs` live-reloads them alone (no search in dev).

The docs have their own CSP. Starlight emits a few inline scripts, so `build.ts` hashes the inline
scripts of every built page into a `/docs/*` block it appends to `dist/_headers`, after the
site-wide block (`! Content-Security-Policy` detaches that one first). Inline style attributes are
allowed on `/docs` only (Expressive Code colours tokens with them; hashing those would pass
Cloudflare's 2,000 characters per `_headers` line), and `'wasm-unsafe-eval'` is for search
(Pagefind). The build fails if a `_headers` line is too long. `public/_headers` itself is
unchanged.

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
python3 e2e/docs_e2e.py                                            # the docs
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

`wrangler.jsonc` makes a Worker named `tonalkit-site`: static assets, plus one script route,
`POST /contribute/upload` (`src/worker.ts`, R131), bound to the R2 bucket
`tonalkit-volunteer-uploads` and a rate limiter, with request logs off. It also attaches `tonalkit.tech` and `www.tonalkit.tech` as Custom Domains. By hand, from `site/` after a release build:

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

5. **Create the volunteer upload bucket (R131), before the first deploy that has it.** Dashboard >
   R2 object storage > Create bucket, name `tonalkit-volunteer-uploads`, location Automatic, default
   storage class. Leave Public access off and don't connect a custom domain or r2.dev URL: only the
   Worker binding and your account reach it. The deploy token needs no R2 permission (bindings ride
   on Workers Scripts > Edit), but a deploy fails while the bucket doesn't exist. Bundles land as
   `quarantine/<deck>/<code>.zip`; download them from the bucket's Objects tab, and delete the object
   when a volunteer asks to be deleted (kit/PROMISES.md).

`workers_dev` is off: the site answers on tonalkit.tech and www.tonalkit.tech only, and a deploy needs no `workers.dev`
subdomain on the account. So until the zone from step 1 is active, a deploy fails at the Custom
Domain step.
