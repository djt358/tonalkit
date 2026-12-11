#!/usr/bin/env bash
# The declared rust-version (workspace Cargo.toml) is a promise: build on exactly that toolchain.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
v="$(msrv)"
require "Rust $v not installed: rustup toolchain install $v --profile minimal" rustup run "$v" rustc --version
cargo "+$v" build --workspace --locked
