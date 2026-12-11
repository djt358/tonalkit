#!/usr/bin/env bash
# Default builds stay free of UniFFI, and the Swift bindings generate with the expected API.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cargo check -p tonalkit-core -p tonalkit -p tonalkit-cli --locked
n="$(cargo tree -p tonalkit-cli -e normal,build --locked | grep -c uniffi || true)"
[[ "$n" == 0 ]] || { echo "error: tonalkit-cli pulls in uniffi ($n lines in cargo tree)" >&2; exit 1; }
scripts/check-swift-bindings.sh
