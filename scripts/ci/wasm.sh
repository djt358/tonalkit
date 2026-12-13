#!/usr/bin/env bash
# The WebAssembly module (crates/tonalkit-wasm), built as the site loads it (--target web): Node
# reproduces the shared fixture's assessment and explanation, and failures throw the library's
# messages. Needs Node >= 22, the wasm32-unknown-unknown target and the wasm-bindgen-cli that
# Cargo.lock pins (scripts/build-wasm.sh --check says what is missing); in CI also the pinned
# wasm-opt (scripts/install-binaryen.sh), so the module tested is the optimised one that deploys.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "node not installed" node --version
require "$(scripts/build-wasm.sh --check 2>&1 || true)" scripts/build-wasm.sh --check
require_pinned_wasm_opt
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
scripts/build-wasm.sh "$out" --target web
TONALKIT_WASM_DIR="$out" node --test crates/tonalkit-wasm/tests/parity.test.mjs
