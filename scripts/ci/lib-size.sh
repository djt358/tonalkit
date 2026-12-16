#!/usr/bin/env bash
# The iOS device library against the spec's 2 MB budget (R145): cross-builds the static library
# for aarch64-apple-ios with the ios profile, exactly as scripts/build-xcframework.sh does, and
# measures its payload with scripts/check-lib-size.sh. Runs on Linux: a static library is an
# archive of objects, so no Apple linker or SDK is involved. Needs the aarch64-apple-ios target
# and llvm-tools.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "aarch64-apple-ios target missing: rustup target add aarch64-apple-ios" \
  sh -c 'rustup target list --installed | grep -qx aarch64-apple-ios'
require "llvm-tools missing: rustup component add llvm-tools" \
  sh -c 'rustup component list --installed | grep -q "^llvm-tools"'
export IPHONEOS_DEPLOYMENT_TARGET="${IPHONEOS_DEPLOYMENT_TARGET:-17.0}"
cargo rustc --locked -p tonalkit-ffi --lib --profile ios --target aarch64-apple-ios --crate-type staticlib
target_dir="${CARGO_TARGET_DIR:-target}"
scripts/check-lib-size.sh "$target_dir/aarch64-apple-ios/ios/libtonalkit_ffi.a"
