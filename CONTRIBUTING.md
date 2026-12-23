# Contributing

tonalkit is early (P0), so expect the design to move. For anything larger than a small fix, open an
issue first and say what you want to change and why. [docs/DEVELOPING.md](docs/DEVELOPING.md) covers the
layout, each binding and the harness.

## Setup

- Rust 1.85 or newer. `rust-toolchain.toml` pins stable with rustfmt and clippy.
- For the harness and the Python bindings: Python 3.11+ and [uv](https://docs.astral.sh/uv/).
  `uv sync` in `harness/` builds the Rust extension, so it needs the Rust toolchain. pyworld builds
  from source on Linux and macOS, which needs a C++ compiler.
- For the WebAssembly module: `rustup target add wasm32-unknown-unknown`, the wasm-bindgen-cli
  version `Cargo.lock` pins (`scripts/build-wasm.sh --check` names it) and Node 22+. Optionally
  binaryen's `wasm-opt` (`scripts/install-binaryen.sh DIR` installs the version CI pins).
- For the site (`site/`): bun, and a Python with `site/e2e/requirements.txt` and Playwright's
  Chromium for the e2e (`SITE_PYTHON` points `scripts/ci-local.sh site` at it). See
  [`site/README.md`](site/README.md).
- For iOS: a Mac with Xcode 15+ and an iOS 17+ Simulator. The steps are in
  [`docs/ios-verification.md`](docs/ios-verification.md).
- For the iOS size check (`scripts/ci-local.sh lib-size`, any OS): `rustup target add
  aarch64-apple-ios` and `rustup component add llvm-tools`. It cross-builds the device library and
  fails over the 2 MB budget ([R145](docs/decisions.md)).

## Before you open a pull request

CI runs these checks, and a pull request should pass them locally first. `scripts/ci-local.sh`
runs every one of them (`--changed` for just what your diff needs, `list` for the jobs); jobs whose
tools are missing report SKIP with the install command:

```sh
scripts/ci-local.sh --changed     # what your diff needs
scripts/ci-local.sh               # everything (ios only on a Mac)
scripts/ci-local.sh rust python   # groups: fmt clippy test msrv deny ffi / harness python-bindings
```

### Local CI: `scripts/ci-local.sh`

The local runner runs the same jobs as `.github/workflows/ci.yml` and `ios.yml`, one script each in `scripts/ci/`. It takes the same flags in every Absurdscale repo; only the jobs differ (`scripts/ci-local.sh list`).

<!-- absurd-tools:begin local-ci (vendored: edit in absurdscale/absurd-tools, then scripts/absurd-sync.sh --update) -->
| Command | Runs |
|---|---|
| `scripts/ci-local.sh` | every job (same as `all`) |
| `scripts/ci-local.sh --changed` | only the jobs your diff needs against `origin/main`, counting uncommitted and untracked files (`--dry-run` shows which and why) |
| `scripts/ci-local.sh JOB...` | the named jobs or groups |
| `scripts/ci-local.sh --strict` | everything, and a SKIP fails: the pre-merge run on the Mac |
| `scripts/ci-local.sh --ref=PR` | a PR's head (or `--ref=BRANCH`) in a throwaway worktree; add `--report` to post a `local/<os>` commit status |

Also `--fail-fast` and `-v` (stream job output). Exit codes: 0 when every job passed or skipped, 1 on a failure, 2 on a usage error. Each job logs to `.build/ci-local/<job>.log`; paste `.build/ci-local/summary.md` into the PR. Jobs marked `macos` report `SKIP (needs macOS)` on Linux, so say in the PR when a change needs the Mac run. A repo's jobs live in `scripts/ci/jobs.sh` and `scripts/ci/<job>.sh`.

The runner, its tests (`scripts/ci-local.sh`, `scripts/ci/tests/ci-local-test.sh`, `scripts/ci/ci-self.sh`) and `scripts/absurd-sync.sh` are vendored from `absurdscale/absurd-tools` at the version in `.absurd-tools.lock`, so they're identical in every repo. Change them there, tag a release, then run `scripts/absurd-sync.sh --update TAG` in each repo. `ci-self` runs `scripts/absurd-sync.sh --check`, which fails on a local edit.
<!-- absurd-tools:end local-ci -->

If you change the Swift bindings or the FFI surface, the `ffi` job (`scripts/check-swift-bindings.sh`)
covers Linux; on a Mac, `scripts/ci-local.sh ios`, or follow the Mac checklist.

## How the code is organised

- **Files.** Small files with one responsibility each. A crate or module that grows two concerns
  gets split along the seam.
- **Tests first.** Add a failing test, then the fix. A behaviour worth changing is worth pinning.
- **Core crates stay pure.** `tonalkit-core`, `-f0`, `-segment`, `-shape`, `-pack`, `-decode`,
  `-fuse`, `-nn` and `tonalkit` use no threads, filesystem, clock or randomness. I/O belongs in the CLI,
  the bindings and the harness.
- **Numbers crossing a boundary are finite.** JSON, Swift and Python never see NaN or infinity
  (R12).
- **One set of numbers.** The CLI, Swift, Python and WebAssembly must reproduce
  `fixtures/spoken-413.assessment.json` within 1e-4, and WebAssembly also
  `fixtures/spoken-413.explain.json`. If a change moves them, regenerate them with
  `UPDATE_FIXTURES=1 cargo test -p tonalkit-cli -p tonalkit` and say why in the pull request.

## Design decisions

When a change settles something the spec leaves open, contradicts, or can't be built as written,
add an entry to [`docs/decisions.md`](docs/decisions.md) with the next `R<n>`. Say what was
decided, why, and what it costs if wrong. Cite the id in the code comment. A test checks that every
cited id has an entry.

## Data, packs and provenance

- Languages and accents are data in `packs/`, not code. A pack's data files must all be listed in
  its `PROVENANCE.toml`, and every source must be a row in `data-register.csv`. `tkh provenance`
  checks both. A pack fitted on corpora lists them (`corpora`), and `tkh provenance` also fails
  while the data root (`--data`, else `$TONEKIT_DATA`) marks one of them stale (R113). See
  [`DATA_PROVENANCE.md`](DATA_PROVENANCE.md).
- Don't commit recordings of anyone without a register row and their release.
- Synthetic or TTS audio is for tests and diagnostics only. It never fits shipped calibration, and
  it never counts toward the gate.

## Scope limits

Some contributions won't be accepted, however they're framed ([README](README.md#-misuse-boundary),
spec §11):

- identifying a speaker's first language, dialect, origin or nativeness;
- speaker embeddings or voice modelling;
- style profiles of named people.

Grading is always relative to targets and accents the caller supplies.

## Licence

tonalkit is dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your option.
Unless you explicitly state otherwise, any contribution you intentionally submit for inclusion is
dual-licensed the same way, without any additional terms or conditions.
