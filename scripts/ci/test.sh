#!/usr/bin/env bash
# The workspace's tests.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cargo test --workspace --locked
