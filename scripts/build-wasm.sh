#!/usr/bin/env bash
# Builds the tonalkit WebAssembly module (crates/tonalkit-wasm) into OUT_DIR:
# tonalkit_wasm.js, tonalkit_wasm_bg.wasm and their TypeScript declarations.
#   scripts/build-wasm.sh OUT_DIR [--target web|nodejs]     (default: web, what the site loads)
# Needs the wasm32-unknown-unknown target and wasm-bindgen-cli at the version Cargo.lock pins;
# runs `wasm-opt -Oz` (binaryen) when it is installed.
set -euo pipefail
usage() { echo "usage: $0 OUT_DIR [--target web|nodejs]" >&2; exit 2; }

[[ $# -ge 1 ]] || usage
out="$1"
shift
target=web
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) [[ $# -ge 2 ]] || usage; target="$2"; shift 2 ;;
    --target=*) target="${1#--target=}"; shift ;;
    *) usage ;;
  esac
done
case "$target" in web | nodejs) ;; *) usage ;; esac
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"

# The wasm-bindgen CLI must match the library exactly, or its output will not load.
want="$(awk '/^name = "wasm-bindgen"$/ { getline; gsub(/version = |"/, ""); print; exit }' Cargo.lock)"
[[ -n "$want" ]] || { echo "error: Cargo.lock pins no wasm-bindgen" >&2; exit 1; }
have="$(wasm-bindgen --version 2>/dev/null | awk '{ print $2 }' || true)"
if [[ "$have" != "$want" ]]; then
  echo "error: wasm-bindgen-cli ${have:-not installed}, Cargo.lock wants $want:" \
    "cargo install wasm-bindgen-cli --version $want --locked" >&2
  exit 1
fi
rustup target list --installed 2>/dev/null | grep -qx wasm32-unknown-unknown ||
  { echo "error: rustup target add wasm32-unknown-unknown" >&2; exit 1; }

cargo build -p tonalkit-wasm --target wasm32-unknown-unknown --profile wasm --locked
target_dir="${CARGO_TARGET_DIR:-$PWD/target}"
wasm-bindgen --target "$target" --out-dir "$out" --out-name tonalkit_wasm \
  "$target_dir/wasm32-unknown-unknown/wasm/tonalkit_wasm.wasm"

if command -v wasm-opt >/dev/null 2>&1; then
  wasm-opt -Oz --enable-bulk-memory --enable-nontrapping-float-to-int --enable-sign-ext \
    --enable-mutable-globals --enable-reference-types --enable-multivalue \
    "$out/tonalkit_wasm_bg.wasm" -o "$out/tonalkit_wasm_bg.wasm"
else
  echo "note: wasm-opt not installed; the module is not size-optimised" >&2
fi
ls -l "$out"
