#!/usr/bin/env bash
# clippy on every target, warnings as errors.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cargo clippy --workspace --all-targets --locked -- -D warnings
