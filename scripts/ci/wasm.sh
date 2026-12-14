#!/usr/bin/env bash
# The WebAssembly module (crates/tonalkit-wasm), built as the site loads it (--target web): Node
# reproduces the shared fixture's assessment and explanation, and failures throw the library's
# messages. Needs Node >= 22, the wasm32-unknown-unknown target and the wasm-bindgen-cli that
# Cargo.lock pins (scripts/build-wasm.sh --check says what is missing); in CI also the pinned
# wasm-opt (scripts/install-binaryen.sh), so the module tested is the optimised one that deploys.
# Then tonalkit-nn's tests on wasm32-wasip1 (R139).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "node not installed" node --version
require "$(scripts/build-wasm.sh --check 2>&1 || true)" scripts/build-wasm.sh --check
require_pinned_wasm_opt
require "wasm32-wasip1 target missing: rustup target add wasm32-wasip1" \
  sh -c 'rustup target list --installed | grep -qx wasm32-wasip1'
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
scripts/build-wasm.sh "$out" --target web
TONALKIT_WASM_DIR="$out" node --test crates/tonalkit-wasm/tests/parity.test.mjs
# tonalkit-nn's tests, golden bits included, on wasm32-wasip1 under Node's WASI: the same bits as
# native (R139). Needs the wasm32-wasip1 target.
CARGO_TARGET_WASM32_WASIP1_RUNNER="node $PWD/scripts/wasi-run.mjs" \
  cargo test --locked --release -p tonalkit-nn --target wasm32-wasip1
