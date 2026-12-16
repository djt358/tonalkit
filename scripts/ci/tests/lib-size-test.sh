#!/usr/bin/env bash
# Tests for scripts/lib-size-lib.sh: the payload of a static library (the bytes an app can link
# from it) read from `llvm-size -A` output, and the verdict against the size budget. Runs
# anywhere: the input is canned `llvm-size -A` text, not a real archive.
#   scripts/ci/tests/lib-size-test.sh
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
# shellcheck source=SCRIPTDIR/../../lib-size-lib.sh
source scripts/lib-size-lib.sh

pass=0
fail=0
check() { # check NAME EXPECTED ACTUAL
  if [[ "$2" == "$3" ]]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2
  fi
}
ok() { if "$@" >/dev/null 2>&1; then echo yes; else echo no; fi; }

# Two archive members as llvm-size -A prints them: a header line per member, a column header,
# one row per section, a Total row, then a blank line.
two_members='tonalkit_ffi-8b5c.tonalkit_ffi.5fc0-cgu.0.rcgu.o   (ex libtonalkit_ffi.a):
section                 size      addr
__text               1100004         0
__gcc_except_tab       35972   1100004
__const                57660   1136000
__eh_frame            100000   1200000
__compact_unwind       80000   1300000
__cstring              20000   1400000
__debug_info          500000         0
__debug_str           300000         0
__apple_names          40000         0
Total                2233636

compiler_builtins-4c00.compiler_builtins.bda0-cgu.000.rcgu.o   (ex libtonalkit_ffi.a):
section                 size      addr
__text                   300         0
__bitcode               6000         0
__cmdline                 12         0
__compact_unwind          32       304
Total                   6344
'

# --- payload ---------------------------------------------------------------------------------
# 1100004+35972+57660+100000+80000+20000 (member 1) + 300+12+32 (member 2)
check "sums loadable sections across members" 1393980 "$(lib_size_payload <<<"$two_members")"
check "leaves out __bitcode (Xcode 14+ links no bitcode)" 0 \
  "$(lib_size_payload <<<$'section size addr\n__bitcode 6000 0\nTotal 6000')"
check "leaves out DWARF (__debug_*)" 0 \
  "$(lib_size_payload <<<$'section size addr\n__debug_line 10 0\n__debug_info 20 0\nTotal 30')"
check "leaves out Apple accelerator tables (__apple_*)" 0 \
  "$(lib_size_payload <<<$'section size addr\n__apple_types 10 0\n__apple_objc 5 0\nTotal 15')"
check "leaves out the LLVM address-significance table" 0 \
  "$(lib_size_payload <<<$'section size addr\n__llvm_addrsig 64 0\nTotal 64')"
check "does not count the Total rows" 7 \
  "$(lib_size_payload <<<$'section size addr\n__text 7 0\nTotal 7')"
check "does not count member header lines" 7 \
  "$(lib_size_payload <<<$'foo.o   (ex libx.a):\nsection size addr\n__text 7 0\nTotal 7')"
check "keeps zero-size sections at zero" 5 \
  "$(lib_size_payload <<<$'section size addr\n__bss 0 0\n__data 5 0\nTotal 5')"
check "counts __bss and __thread_bss (they cost memory, if not file bytes)" 12 \
  "$(lib_size_payload <<<$'section size addr\n__bss 8 0\n__thread_bss 4 0\nTotal 12')"
check "empty input is 0" 0 "$(lib_size_payload </dev/null)"
check "deterministic" "$(lib_size_payload <<<"$two_members")" "$(lib_size_payload <<<"$two_members")"
big=$'section size addr\n__text 4294967296 0\n__const 4294967296 0\nTotal 8589934592'
check "sums past 32 bits exactly" 8589934592 "$(lib_size_payload <<<"$big")"
check "rejects a non-numeric size" no \
  "$(ok lib_size_payload <<<$'section size addr\n__text 12x 0\nTotal 12')"
check "rejects input with no sections table (not llvm-size -A output)" no \
  "$(ok lib_size_payload <<<'error: libx.a: No such file or directory')"

# --- verdict ---------------------------------------------------------------------------------
check "under budget passes" yes "$(ok lib_size_within_budget 1000 2000)"
check "exactly at budget passes (the budget is inclusive: <= 2 MB)" yes "$(ok lib_size_within_budget 2097152 2097152)"
check "one byte over fails" no "$(ok lib_size_within_budget 2097153 2097152)"
check "zero payload fails (an empty library is a broken build, not a small one)" no "$(ok lib_size_within_budget 0 2097152)"
for bad in "" -1 1.5 2MB " 12" abc; do
  check "payload '$bad' is rejected" no "$(ok lib_size_within_budget "$bad" 2097152)"
  check "budget '$bad' is rejected" no "$(ok lib_size_within_budget 1000 "$bad")"
done
check "the default budget is the spec's 2 MB (section 10)" 2097152 "$lib_size_default_budget"

# --- human-readable --------------------------------------------------------------------------
check "MiB with two decimals" "1.82 MiB" "$(lib_size_mib 1903919)"
check "MiB of zero" "0.00 MiB" "$(lib_size_mib 0)"
check "MiB of the budget" "2.00 MiB" "$(lib_size_mib 2097152)"

printf 'lib-size: %d passed, %d failed\n' "$pass" "$fail"
[[ "$fail" == 0 ]]
