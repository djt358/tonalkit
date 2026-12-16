#!/usr/bin/env bash
# Tests for this repo's jobs: the table against the workflows and the --changed path rules.
# scripts/ci/tests/ci-local-test.sh covers the runner itself.
#   scripts/ci/tests/jobs-test.sh
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
# shellcheck source=SCRIPTDIR/../jobs.sh
source scripts/ci/jobs.sh

pass=0
fail=0
check() { # check NAME EXPECTED ACTUAL
  if [[ "$2" == "$3" ]]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2
  fi
}
words() { tr '\n' ' ' | tr -s ' ' | sed 's/^ //; s/ $//'; }

# Every workflow job has a local job of the same name (and the reverse, but ci-self).
wf="$( { sed -n '/^jobs:/,$p' .github/workflows/ci.yml .github/workflows/ios.yml | grep -E '^  [a-z][a-z-]*:$' | tr -d ' :'; echo ci-self; } | sort | words)"
check "jobs match the workflows" "$wf" "$(ci_jobs | awk '{ print $1 }' | sort | words)"
check "msrv reads Cargo.toml" "$(grep -oE 'rust-toolchain@[0-9.]+' .github/workflows/ci.yml | head -n 1 | cut -d@ -f2)" \
  "$(bash -c 'source scripts/ci/lib.sh; msrv')"

dedupe() { awk '!seen[$0]++' | words; }
while IFS='|' read -r path want; do
  [[ -z "$path" || "$path" == \#* ]] && continue
  check "jobs for $path" "$want" "$(ci_jobs_for_path "$path" | dedupe)"
done <<'ROWS'
crates/tonalkit-core/src/lib.rs|no-audio fmt clippy test msrv ffi python-bindings harness wasm site lib-size
crates/tonalkit-ffi/src/lib.rs|no-audio fmt clippy test msrv ffi python-bindings harness wasm site ios lib-size
crates/tonalkit-ffi/Cargo.toml|no-audio fmt clippy test msrv deny ffi python-bindings harness wasm site ios lib-size
crates/tonalkit-ffi/uniffi.toml|no-audio test python-bindings wasm site ios ffi
crates/tonalkit-wasm/tests/parity.test.mjs|no-audio test python-bindings wasm site
Cargo.lock|no-audio fmt clippy test msrv deny ffi python-bindings harness wasm site lib-size
Cargo.toml|no-audio fmt clippy test msrv deny ffi python-bindings harness wasm site lib-size
deny.toml|no-audio deny
fixtures/spoken-413.json|no-audio test python-bindings wasm site
fixtures/spoken-413.explain.json|no-audio test python-bindings wasm site
third_party/pyin/src/lib.rs|no-audio fmt clippy test msrv ffi python-bindings harness wasm site deny ios lib-size
third_party/pyin/Cargo.toml|no-audio fmt clippy test msrv deny ffi python-bindings harness wasm site ios lib-size
scripts/build-wasm.sh|no-audio wasm site
scripts/wasi-run.mjs|no-audio wasm site
scripts/ci/wasm.sh|wasm no-audio
swift/TonalkitSmoke/Package.swift|no-audio ios
kit/index.html|no-audio kit site
kit/CONSENT.md|no-audio kit site
kit/deck/s05-v1.json|no-audio kit site
kit/assemble-site.sh|no-audio kit site
harness/src/tonekit_harness/contracts/bundle.py|no-audio kit harness
harness/pyproject.toml|no-audio harness
packs/mandarin/pack.json|no-audio harness site
data-register.csv|no-audio harness
scripts/ci/kit.sh|kit no-audio
scripts/ci-local.sh|ci-self no-audio
.absurd-tools.lock|ci-self no-audio
scripts/absurd-sync.sh|ci-self no-audio
AGENTS.md|ci-self no-audio
CLAUDE.md|ci-self no-audio
CONTRIBUTING.md|ci-self no-audio
scripts/check-swift-bindings.sh|no-audio ffi
scripts/release-swift.sh|ci-self no-audio
scripts/build-xcframework.sh|no-audio ios
scripts/check-lib-size.sh|no-audio lib-size
scripts/lib-size-lib.sh|ci-self no-audio lib-size
scripts/ci/lib-size.sh|lib-size no-audio
scripts/ci/tests/lib-size-test.sh|ci-self no-audio
scripts/release-swift-lib.sh|ci-self no-audio
scripts/ci/tests/release-swift-test.sh|ci-self no-audio
docs/README.md|no-audio
scripts/install-binaryen.sh|no-audio wasm site
scripts/ci/site.sh|site no-audio
site/src/demo/main.ts|no-audio site
site/wrangler.jsonc|no-audio site
kit/app/capture.js|no-audio kit site
packs/cmn/cmn.toml|no-audio harness site
.github/workflows/site.yml|no-audio site
ROWS

echo "jobs tests: $pass passed, $fail failed"
((fail == 0))
