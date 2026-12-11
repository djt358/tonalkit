#!/usr/bin/env bash
# Default builds stay free of UniFFI, and the Swift bindings generate with the expected API.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cargo check -p tonekit-core -p tonekit -p tonekit-cli --locked
n="$(cargo tree -p tonekit-cli -e normal,build --locked | grep -c uniffi || true)"
[[ "$n" == 0 ]] || { echo "error: tonekit-cli pulls in uniffi ($n lines in cargo tree)" >&2; exit 1; }
scripts/check-swift-bindings.sh
