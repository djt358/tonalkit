# shellcheck shell=bash
# The pure half of scripts/check-lib-size.sh: what counts towards the iOS library's size budget,
# and the verdict. Sourced by check-lib-size.sh and by scripts/ci/tests/lib-size-test.sh.
#
# The budget (spec section 10, "stripped static library <= 2 MB") is measured as the library's
# *payload*: the summed sizes of the Mach-O sections an app can link from it, read from
# `llvm-size -A`. Left out are the parts of the archive no app ships: symbol tables and DWARF
# (`__debug_*`, `__apple_*`), the address-significance table, and `__bitcode` (embedded by the
# prebuilt compiler_builtins; Xcode 14 and later link no bitcode). R145 in docs/decisions.md has
# the reasoning and what the old `strip -S -x` file size measured instead.

# shellcheck disable=SC2034  # used by the sourcing scripts
lib_size_default_budget=2097152

# lib_size_payload < LLVM_SIZE_A_OUTPUT: prints the payload in bytes. Fails on input that is not
# `llvm-size -A` output, or on a size that is not a whole number.
lib_size_payload() {
  awk '
    /^section[[:space:]]+size/ { seen = 1; next }
    $1 == "Total" || NF == 0 { next }
    /\(ex .*\):$/ || /:$/ { next }
    $1 ~ /^__/ && NF >= 2 {
      if ($2 !~ /^[0-9]+$/) { bad = 1; exit }
      if ($1 == "__bitcode" || $1 ~ /^__debug/ || $1 ~ /^__apple_/ || $1 == "__llvm_addrsig") next
      sum += $2
      next
    }
    { other = 1 }
    END {
      if (bad) exit 2
      if (!seen && (other || sum > 0)) exit 3
      printf "%.0f\n", sum
    }'
}

# lib_size_within_budget PAYLOAD BUDGET: succeeds when 0 < PAYLOAD <= BUDGET, both whole numbers.
lib_size_within_budget() {
  [[ "${1:-}" =~ ^[0-9]+$ && "${2:-}" =~ ^[0-9]+$ ]] || return 2
  (($1 > 0 && $1 <= $2))
}

# lib_size_mib BYTES: e.g. "1.82 MiB".
lib_size_mib() {
  awk -v b="$1" 'BEGIN { printf "%.2f MiB\n", b / 1048576 }'
}
