#!/usr/bin/env bash
# Installs binaryen's wasm-opt at the pinned version (Linux x86_64 release, checksum verified), so
# CI tests and deploys the same size-optimised module (scripts/build-wasm.sh runs `wasm-opt -Oz`).
#   scripts/install-binaryen.sh DEST_DIR      wasm-opt lands in DEST_DIR/bin; add that to PATH
#   scripts/install-binaryen.sh --version     the pinned version (as `wasm-opt --version` names it)
set -euo pipefail
VERSION=125
SHA256=7c3bc16599c8274a04d34a504fe4be2047884f900e0e2da2f6fb9cd667183be4

[[ $# -eq 1 ]] || { echo "usage: $0 DEST_DIR | --version" >&2; exit 2; }
if [[ "$1" == --version ]]; then
  echo "version_$VERSION"
  exit 0
fi
[[ "$(uname -sm)" == "Linux x86_64" ]] || { echo "error: only Linux x86_64 is pinned here" >&2; exit 1; }

dest="$1"
tarball="binaryen-version_${VERSION}-x86_64-linux.tar.gz"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 3 -o "$tmp/$tarball" \
  "https://github.com/WebAssembly/binaryen/releases/download/version_${VERSION}/$tarball"
echo "$SHA256  $tmp/$tarball" | sha256sum -c --quiet -
mkdir -p "$dest/bin"
tar -xzf "$tmp/$tarball" -C "$tmp"
install -m 0755 "$tmp/binaryen-version_${VERSION}/bin/wasm-opt" "$dest/bin/wasm-opt"
"$dest/bin/wasm-opt" --version
