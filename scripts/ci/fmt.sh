#!/usr/bin/env bash
# rustfmt, the whole workspace.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cargo fmt --all --check
