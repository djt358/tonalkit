# shellcheck shell=bash
# Shared helpers for scripts/ci/*.sh. Sourcing it moves to the repo root.
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"

skip() { echo "skip: $*"; exit 0; }

# require REASON PROBE...: continue if PROBE succeeds; otherwise skip locally, fail in CI.
require() {
  local reason="$1"
  shift
  "$@" >/dev/null 2>&1 && return 0
  if [[ "${CI:-}" == true ]]; then
    echo "error: $reason" >&2
    exit 1
  fi
  skip "$reason"
}

# The declared rust-version in the workspace Cargo.toml (the msrv job builds on it).
msrv() { sed -n 's/^rust-version = "\(.*\)"/\1/p' Cargo.toml | head -n 1; }

# In CI, wasm-opt at the version scripts/install-binaryen.sh pins: the jobs that test the WASM
# module must test the size-optimised one that deploys. Locally, scripts/build-wasm.sh runs
# whatever wasm-opt is installed (or none, with a note).
require_pinned_wasm_opt() {
  [[ "${CI:-}" == true ]] || return 0
  local want
  want="$(scripts/install-binaryen.sh --version)"
  require "wasm-opt $want not installed: scripts/install-binaryen.sh DIR, then add DIR/bin to PATH" \
    bash -c "wasm-opt --version | grep -qF '($want)'"
}
