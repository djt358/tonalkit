# tonalkit.tech launch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A public, working build on tonalkit.tech by 15 Dec 2026: a developer page plus a live demo that runs the real tonalkit engine in the visitor's browser and shows, with clean animation, how each syllable's tone was measured against its target, with advice such as "start higher".

**Architecture:** Rename the library from `tonekit` to `tonalkit` (Task 1). Add a `tonalkit-wasm` crate (wasm-bindgen, JSON in and out, mirroring `tonalkit-py`) plus a pure `explain` function in the facade that gives the demo everything it draws (Task 2). A static TypeScript site in `site/` runs the engine in a Web Worker, captures audio with the recording kit's proven modules, and renders an animated SVG readout (Task 3). A Cloudflare Workers static-assets deploy and CI jobs ship it (Task 4).

**Tech Stack:** Rust stable (MSRV 1.85), wasm-bindgen 0.2 (version pinned by Cargo.lock), wasm32-unknown-unknown; TypeScript, bun (build, test), biome (lint, format); Playwright (Python, as the kit's e2e already uses) for end-to-end; Cloudflare Workers static assets via wrangler.

**Spec:** Plan doc https://claude.ai/artifact/REXFzDeQTwhFUgh4NCSpzq (section "Goal 3: live demo") and DJ's 11 Dec message: the demo must (a) use the model in whatever state it is in, (b) show the model's differentiation visually: clean animation and readout, plus advice like "start higher". Grant rule: "Public and live on a .tech domain", "Working builds only", "live with people using it".

## Global Constraints

- Commits: author and committer `deej <github@absurdscale.com>`; no `Co-Authored-By` or other Claude trailers; unsigned (`-c commit.gpgsign=false`). Conventional-commit subjects as in `git log`.
- Branches: `{type}/{what}`, never `claude/...`.
- Core crates stay pure (no threads, filesystem, clock, randomness). I/O lives in bindings, CLI, harness, site.
- Numbers crossing a boundary are finite (R12). JSON never carries NaN or infinity.
- One set of numbers: every front end, now including WASM, reproduces `fixtures/spoken-413.assessment.json` within 1e-4.
- `deny.toml` policy holds: permissive licences only, no network or TLS crates.
- Privacy: audio never leaves the device. Site has no analytics, cookies, third-party scripts or fonts, and no upload endpoint. CSP `connect-src 'self'`.
- Misuse boundary (README): no accent, L1, dialect or origin identification in the demo; grade only against the target the card states.
- Copy: terse, plain, no em-dashes, no jargon on the demo page. Scores are labelled "Research preview: scores use unfitted starting values."
- TDD throughout: failing test first. Tests exhaustive for the pure logic.
- Site: TypeScript, bun, biome. Static output only. No framework; no chart library.

## Review Focus

1. Microphone denied, unavailable, or inside an in-app browser (WeChat, Instagram): the demo explains and offers "Try a sample" instead of dying. Test in Task 3.
2. Silence, a cough, or speech in the wrong language: engine returns NotMeasured syllables; the readout says it couldn't hear a tone, never shows a fake score. Test in Tasks 2 and 3.
3. Recording longer than the cap (demo cap 4 s; engine cap 30 s) or sample rates other than 48 k/44.1 k: auto-stop at the cap; resample handles any rate. Test in Task 3.
4. Low-end phone: analysis takes seconds; UI shows progress and stays responsive (Web Worker). Test that the UI thread never calls the engine directly (Task 3).
5. Reduced motion and screen readers: `prefers-reduced-motion` skips animation; an ARIA live region reads the result. Test in Task 3.

---

### Task 1: Rename the library from tonekit to tonalkit

Branch `refactor/rename-to-tonalkit` from `main`.

**Rules:**
- Rename: crate directories and package names (`crates/tonekit*` → `crates/tonalkit*`), Rust lib names, the CLI binary (`tonalkit`), the Python module (`tonalkit_py`), the Swift module and XCFramework (`Tonalkit`, `swift/TonekitSmoke` → `swift/TonalkitSmoke`), public schema strings (`"tonekit.<x>.v1"` → `"tonalkit.<x>.v1"`), and living docs (README, CONTRIBUTING, MODEL_CARD, ios-verification, crate descriptions, scripts, CI workflows and `scripts/ci/*`).
- Keep: the harness's internal package `tonekit_harness` and its `tkh` command, the `TONEKIT_DATA` env var, the recording kit's wire formats and ids (`kit/`, `kit/schema/`: volunteers' existing bundles must still pass intake), and dated historical docs (`docs/research/`, `docs/superpowers/`, `docs/s05/`, existing entries in `docs/decisions.md`).
- Add `docs/decisions.md` entry `### R126: The library is tonalkit` (Decision / Why / Cost if wrong, in the file's style): brand matches tonalkit.tech and the repo; `tonekit` collides with guitar-tone and fitness products; tōnkit rejected (registries are ASCII-only, npm `tonkit` taken); kit and harness ids kept so existing data still reads.
- Regenerate the fixture: `UPDATE_FIXTURES=1 cargo test -p tonalkit-cli`; the only diff allowed in `fixtures/spoken-413.assessment.json` is the schema string.

- [ ] Step 1: `git mv` directories, then rewrite identifiers. Build: `cargo build --workspace` passes.
- [ ] Step 2: Regenerate fixture; `git diff fixtures/` shows only the schema string.
- [ ] Step 3: Run `scripts/ci-local.sh` (Linux jobs). Expected: every non-macOS job PASS.
- [ ] Step 4: `git grep -n -i tonekit` returns only the kept categories above. List them in the report.
- [ ] Step 5: Commit (`refactor: rename the library to tonalkit`), plus the R126 decision in the same or a second commit.

### Task 2: tonalkit-wasm and the explain function

Branch `feat/web-engine` from Task 1's head.

**Files:**
- Create: `third_party/pyin/` (pyin 1.2.0 from crates.io, LICENSE kept), `crates/tonalkit-wasm/{Cargo.toml,src/lib.rs,tests/parity.test.mjs}`, `crates/tonalkit-core/src/explain.rs`, `crates/tonalkit/src/explain.rs`, `crates/tonalkit/tests/explain.rs`, `scripts/build-wasm.sh`, `scripts/ci/wasm.sh`
- Modify: root `Cargo.toml` (`[patch.crates-io] pyin = { path = "third_party/pyin" }`), `crates/tonalkit/src/lib.rs`, `crates/tonalkit-core/src/lib.rs`, `deny.toml` if needed, `scripts/ci/jobs.sh`, `scripts/ci/tests/jobs-test.sh`, `.github/workflows/ci.yml`, `README.md` (layout row + a WASM section), `docs/decisions.md` (R127: vendored pyin fork, why, upstream PR planned)

**Interfaces (Produces):**
- Rust: `pub fn explain(analysis: &Analysis, pack: &LanguagePack, request: &AssessRequest) -> Result<Explanation, AssessError>` re-exported from `tonalkit`.
- `Explanation` (in `tonalkit-core`, serde, also `uniffi::Record` under `ffi`), JSON shape exactly:
```json
{
  "schema": "tonalkit.explain.v1",
  "frame_ms": 10,
  "duration_ms": 1330.0,
  "pitch": [{ "t_ms": 0.0, "chao": 3.2, "voiced_p": 0.91 }],
  "syllables": [{
    "label": "yi", "expected": "4", "heard": "4", "p_correct": 0.73,
    "start_ms": 120.0, "end_ms": 370.0,
    "measured": [10 Chao values] , "target": [10 Chao values],
    "deltas": [{ "kind": "StartHigher", "amount": 1.2 }],
    "status": "measured" | "partial" | "not_measured"
  }],
  "overall": 0.71,
  "intended_rank": 1
}
```
  `pitch[].chao` is `null` for unvoiced frames, using the analysis register (`st_to_chao`). `measured` is `null` when not measured. `target` is the weight-averaged contour of the pack's expected components for that syllable in context (same context assess uses). Spans come from closed-set decoding of the intended candidate. `syllables[i].p_correct`, `heard`, `deltas`, `overall`, `intended_rank` equal `assess` output for the same request.
- WASM (wasm-bindgen, errors as thrown `Error` with the library's message): `analyze(pcm: Float32Array, sampleRate: number, registerJson?: string): string`, `assess(analysisJson, packToml, calibJson | undefined, requestJson): string`, `decode(...)`, `lattice(...)`, `explain(analysisJson, packToml, calibJson | undefined, requestJson): string`. Signatures mirror `crates/tonalkit-py/src/lib.rs`.
- `scripts/build-wasm.sh OUT_DIR [--target web|nodejs]`: builds release `wasm32-unknown-unknown`, runs `wasm-bindgen` (version from Cargo.lock), runs `wasm-opt -Oz` when installed. Output module name `tonalkit_wasm`.

**Spike facts (11 Dec):** pyin's C-FFI (`src/lib.rs`: the `libc` imports, `std::mem`, `std::slice`, and the `#[no_mangle] pub unsafe extern "C" fn pyin`) must be `#[cfg(not(target_arch = "wasm32"))]`; `getrandom = { version = "0.2", features = ["js"] }` as a wasm32-only dependency of `tonalkit-wasm`. With those, Node reproduced the fixture with 0 diffs; analyze of 1.33 s took about 310 ms.

- [ ] Step 1: Failing tests in `crates/tonalkit/tests/explain.rs` on `fixtures/spoken-413.wav` with request tones 4 1 3, labels yi bei shui: 3 syllables; spans ordered, non-overlapping, inside `duration_ms`; `pitch.len()` equals the f0 frame count; every number finite; `p_correct`, `heard`, `deltas`, `overall`, `intended_rank` equal `assess`'s; tone 1 target flat within 0.5 Chao and above 4; tone 4 target onset minus offset greater than 2; silence (1 s zeros) gives every syllable `not_measured`, `measured: null`, and no error; a request whose tone is not in the pack returns the same error `assess` returns. Plus a serde snapshot (insta) of the fixture's explanation.
- [ ] Step 2: Run, see them fail. Implement `explain`. Run, see them pass.
- [ ] Step 3: Vendor pyin with the cfg gates; `cargo test --workspace` still green (native unchanged).
- [ ] Step 4: Failing Node test `crates/tonalkit-wasm/tests/parity.test.mjs` (`node --test`): assess output equals `fixtures/spoken-413.assessment.json` within 1e-4; explain output equals the Rust snapshot within 1e-4; empty audio, 44.1 kHz input, 31 s input and a malformed pack each throw with the library's message. Implement the crate and `build-wasm.sh`. Pass.
- [ ] Step 5: Write the fixture explanation to `site/src/fixtures/explain-413.json` (Task 3 consumes it).
- [ ] Step 6: CI job `wasm` (row in jobs.sh, path rules, jobs-test rows, ci.yml job): installs target and pinned wasm-bindgen-cli, builds, runs the Node test. `scripts/ci-local.sh wasm` and `ci-self` PASS. `cargo deny check` PASS.
- [ ] Step 7: Commit per green group. Report wasm size raw and gzipped, and analyze time.

### Task 3: The site and the demo

Branch `feat/web-demo-site` (parallel with Tasks 1 to 2; `site/` only). Use design skills: `design:ux-copy` for all copy, `design:accessibility-review` before finishing, `design:design-critique` on screenshots of each state.

**Files:** `site/{package.json,biome.json,tsconfig.json,build.ts,README.md}`, `site/public/{_headers,favicon.svg,samples/}`, `site/src/` split by responsibility, e.g. `engine/{worker.ts,client.ts,types.ts}`, `audio/{recorder.ts}`, `readout/{scale.ts,advice.ts,render.ts,animate.ts}`, `demo/{cards.ts,state.ts,main.ts}`, `pages/{index.html,demo.html,style.css}`, `site/tests/*.test.ts`, `site/e2e/e2e.py`.

**Interfaces:**
- Consumes: the engine module `tonalkit_wasm` (Task 2) served at `/engine/tonalkit_wasm.js` + `_bg.wasm`; the `Explanation` JSON (schema above; copy into `engine/types.ts`). Until Task 2 lands, tests use a hand-written `site/src/fixtures/explain-413.json` matching the schema; Task 2 overwrites it with the real one.
- Audio: import `capture-worklet.js`, `resample.js`, `capture.js` from `../kit/app/` (single source of truth; already proven on iOS Safari with AGC, echo cancellation and noise suppression off). Do not copy them.
- Pack: bundle `packs/cmn/cmn.toml` and `cmn.calib.json` as text.

**Demo behaviour:**
- Cards (each states its tones; the request's `intended` is the card): 妈 mā (1), 麻 má (2), 马 mǎ (3), 骂 mà (4), 一杯水 yì bēi shuǐ (4 1 3), 水果 shuí guǒ (2 3), 不对 bú duì (2 4). Each card shows its target shape as a small animated contour glyph before recording, so a visitor who reads no Mandarin knows what to aim for.
- Record: tap or Space to start; stops on tap, Space, 4 s cap, or 0.8 s of silence after speech. Live level meter while recording.
- Analyse in the Web Worker; show progress; the UI thread never imports the engine.
- Readout animation (skipped under `prefers-reduced-motion`): pitch trace draws left to right on a Chao 1 to 5 band grid scaled to the speaker's register; syllable regions shade in; each target contour fades in as a ghost and the measured contour settles onto it; per-syllable chip shows tone heard, a match meter from `p_correct`, and advice text.
- Advice text (pure function `adviceFor(delta): string`, exhaustive tests over every `DeltaKind`): StartHigher "Start higher", StartLower "Start lower", EndHigher "End higher", EndLower "End lower", TurnEarlier "Turn earlier", TurnLater "Turn later", WiderRange "Use more of your range", NarrowerRange "Keep it tighter". Show at most two per syllable, largest `amount` first.
- Not measured: "Couldn't hear a clear tone here. Try again a little louder or closer." Never a score.
- "Try a sample" runs bundled sample WAVs through the same worker path. Use `fixtures/spoken-413.wav` (synthetic, labelled as such) until DJ's own recordings are added to `site/public/samples/`.
- Errors: mic denied, no mic, unsupported browser, in-app browser (reuse the kit's detection from `kit/app/browser.js`): explain in one line and offer the sample.
- Badge: "Research preview: scores use unfitted starting values."
- Privacy line on both pages: "Your voice never leaves this device. No accounts, no analytics, no cookies."

**Developer page (`/`):** hero "tonalkit: lexical tone, measured on-device."; what it does (grades tone against a stated target, returns distance, likelihood and advice; tone lattice for rescoring; sandhi and neutral tone; languages and accents as data packs); demo call to action; snippets for Rust, Swift, Python and JavaScript using the real renamed APIs; honest status (P0 built, Mandarin pack unfitted, P1 fitting next); misuse boundary; licence MIT OR Apache-2.0; GitHub link; "Made by Absurdscale".

**`_headers`:** CSP `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`, plus `Permissions-Policy: microphone=(self)`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`.

- [ ] Step 1: Scaffold with bun + biome + tsconfig strict; `bun test` and `bunx biome check` run (empty).
- [ ] Step 2: TDD the pure modules: `scale.ts` (Chao to SVG y, time to x, null gaps split the path), `advice.ts`, `state.ts` (recorder and demo state machine: idle, recording, analysing, result, error; every transition tested including the cap and silence stops), explanation validation (reject wrong schema, non-finite numbers).
- [ ] Step 3: Worker and client: client posts PCM, receives Explanation; test with a fake worker.
- [ ] Step 4: Render and animate; pages and copy (ux-copy skill).
- [ ] Step 5: `build.ts` writes `site/dist/` (pages, bundled JS, `engine/` from `scripts/build-wasm.sh` output dir passed by env `ENGINE_DIR`, pack text, samples, `_headers`).
- [ ] Step 6: e2e (`site/e2e/e2e.py`, headless Chromium with `--use-file-for-fake-audio-capture` on `fixtures/spoken-413.wav`, as `kit/tests/e2e.py` does): sample path renders 3 syllable chips; fake-mic path renders a result; mic-denied path shows the sample offer; no request leaves the origin (assert every network request URL is same-origin).
- [ ] Step 7: Screenshots of each state at 390x844 and 1280x800 into the report; accessibility review; fix findings.
- [ ] Step 8: Commit per green group.

### Task 4: Deploy and CI wiring

Branch: the merged demo branch.

**Files:** `site/wrangler.jsonc` (name `tonalkit-site`, `assets.directory` `./dist`, no Worker script, `compatibility_date` today), `.github/workflows/site.yml`, `scripts/ci/site.sh`, rows in `scripts/ci/jobs.sh` and `scripts/ci/tests/jobs-test.sh`.

- [ ] Step 1: CI job `site`: builds the engine, `bun install --frozen-lockfile`, `bunx biome ci`, `bun test`, builds, runs e2e. `scripts/ci-local.sh site` and `ci-self` PASS.
- [ ] Step 2: `site.yml`: on push to `main` touching `site/**`, `crates/**`, `packs/**`, `third_party/**`, and on `workflow_dispatch`: run the `site` job, then `cloudflare/wrangler-action` deploy with secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. Pin actions by major version as ci.yml does.
- [ ] Step 3: `site/README.md`: local dev (`bun run dev`), build, deploy, and the one-time Cloudflare setup DJ does (domain onto Cloudflare, custom domain on the Worker, token with "Workers Scripts: Edit" and "Workers Routes/Custom domains" scope, two repo secrets).
- [ ] Step 4: Commit.
