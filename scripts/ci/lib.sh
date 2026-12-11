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
