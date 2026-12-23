#!/usr/bin/env bash
# Checks a static library of tonalkit against the iOS size budget (spec section 10: <= 2 MB for
# the device slice). Measures the payload (scripts/lib-size-lib.sh) with rustc's own llvm-size,
# so the number is the same on Linux and macOS. Exits 1 when over budget.
#
# Usage: scripts/check-lib-size.sh LIBRARY.a [BUDGET_BYTES]
#   BUDGET_BYTES defaults to 2097152 (2 MiB).
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=SCRIPTDIR/lib-size-lib.sh
source scripts/lib-size-lib.sh

fail() { printf 'check-lib-size: %s\n' "$*" >&2; exit 2; }

[[ $# -ge 1 && $# -le 2 ]] || fail "usage: scripts/check-lib-size.sh LIBRARY.a [BUDGET_BYTES]"
lib=$1
budget=${2:-$lib_size_default_budget}
[[ -f "$lib" ]] || fail "no such library: $lib"
[[ "$budget" =~ ^[0-9]+$ && "$budget" -gt 0 ]] || fail "budget '$budget' is not a positive whole number of bytes"

host=$(rustc -vV | sed -n 's/^host: //p')
llvm_size=$(rustc --print sysroot)/lib/rustlib/$host/bin/llvm-size
[[ -x "$llvm_size" ]] || fail "rustc's llvm-size not found ($llvm_size). Run: rustup component add llvm-tools"

sizes=$("$llvm_size" -A "$lib") || fail "llvm-size could not read $lib"
payload=$(lib_size_payload <<<"$sizes") || fail "could not read the section sizes of $lib"

printf '    payload %s bytes (%s), budget %s bytes (%s)\n' \
    "$payload" "$(lib_size_mib "$payload")" "$budget" "$(lib_size_mib "$budget")"
if lib_size_within_budget "$payload" "$budget"; then
    echo "    within budget"
else
    echo "    OVER BUDGET (or empty): $lib" >&2
    exit 1
fi
