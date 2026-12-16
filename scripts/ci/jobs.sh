# shellcheck shell=bash
# The CI jobs, for scripts/ci-local.sh: the jobs of .github/workflows/ci.yml and ios.yml,
# one script each in scripts/ci/. Adding a job: its script, a row here, a path rule below,
# rows in scripts/ci/tests/jobs-test.sh, and the workflow job.

# NAME HOST DESCRIPTION, in run order (cheap first). HOST is any or macos.
ci_jobs() {
  cat <<'ROWS'
ci-self          any    tests for scripts/ci-local.sh, this job table and the path rules
no-audio         any    no recordings of people in the repository (it's public)
fmt              any    cargo fmt --check
clippy           any    clippy on every target, -D warnings
test             any    cargo test --workspace --locked
msrv             any    build on the declared rust-version (Cargo.toml)
deny             any    cargo-deny: licenses, advisories, bans, sources
ffi              any    default builds have no UniFFI; Swift bindings have the expected API
kit              any    recording kit: node unit tests, headless-Chromium end to end
harness          any    harness pytest and the provenance register (uv)
python-bindings  any    tonalkit-py gives the CLI's numbers (uv, pytest)
wasm             any    tonalkit-wasm gives the CLI's numbers in Node (wasm-bindgen, node --test)
site             any    tonalkit.tech on the real engine: bun test, biome, build, headless-Chromium e2e
lib-size         any    iOS device library (cross-built, ios profile) within the 2 MB budget
ios              macos  XCFramework build, then Swift tests on the iOS Simulator
ROWS
}

ci_groups() {
  echo "rust fmt clippy test msrv deny ffi"
  echo "python harness python-bindings"
}

# --changed: the jobs a change to PATH needs. Mirrors the workflows' scope.
ci_jobs_for_path() {
  local p="$1"
  case "$p" in
    scripts/ci-local.sh | scripts/ci/jobs.sh | scripts/ci/ci-self.sh | scripts/ci/lib.sh | scripts/ci/tests/*) echo ci-self ;;
    .absurd-tools.lock | scripts/absurd-sync.sh | AGENTS.md | CLAUDE.md | CONTRIBUTING.md) echo ci-self ;; # absurd-sync --check
    scripts/ci/*.sh) basename "$p" .sh ;;
    # The release script's pure half is tested by scripts/ci/tests/release-swift-test.sh.
    scripts/release-swift.sh | scripts/release-swift-lib.sh) echo ci-self ;;
    # The size check's pure half is tested by scripts/ci/tests/lib-size-test.sh.
    scripts/lib-size-lib.sh) echo ci-self ;;
  esac
  # Any new file could be a recording.
  echo no-audio
  case "$p" in
    *.rs) printf '%s\n' fmt clippy test msrv ffi python-bindings harness wasm site ;;
    Cargo.toml | */Cargo.toml | Cargo.lock | rust-toolchain.toml)
      printf '%s\n' fmt clippy test msrv deny ffi python-bindings harness wasm site
      ;;
    deny.toml) echo deny ;;
    crates/* | fixtures/*) printf '%s\n' test python-bindings wasm site ;;
  esac
  case "$p" in
    # Vendored crates (R127): compiled into every build, but not ours to format or lint.
    third_party/*) printf '%s\n' test msrv deny ffi python-bindings harness wasm site ios ;;
    scripts/build-wasm.sh | scripts/install-binaryen.sh | scripts/wasi-run.mjs) printf '%s\n' wasm site ;;
  esac
  case "$p" in
    crates/tonalkit-ffi/* | swift/* | scripts/build-xcframework.sh | scripts/check-ffi-symbols.sh) echo ios ;;
  esac
  case "$p" in
    crates/tonalkit-ffi/* | scripts/check-swift-bindings.sh) echo ffi ;;
  esac
  case "$p" in
    kit/* | harness/src/tonekit_harness/contracts/*) echo kit ;;
  esac
  case "$p" in
    harness/* | packs/* | data-register.csv) echo harness ;;
  esac
  case "$p" in
    # The site bakes in the pack, imports the kit's capture modules and serves the whole kit at
    # /contribute/ (R130).
    site/* | packs/* | kit/* | .github/workflows/site.yml) echo site ;;
  esac
  case "$p" in
    scripts/check-no-audio.sh) echo no-audio ;;
  esac
  case "$p" in
    # Anything compiled into the iOS library, and the check itself (R145).
    crates/*/src/* | crates/*/Cargo.toml | Cargo.toml | Cargo.lock | rust-toolchain.toml | third_party/*) echo lib-size ;;
    scripts/check-lib-size.sh | scripts/lib-size-lib.sh) echo lib-size ;;
  esac
  return 0
}
