#!/usr/bin/env bash
# Tests for scripts/release-swift-lib.sh: the root Package.swift a Swift release tags, and the
# checks on its version and checksum. Runs anywhere (no Xcode): the Mac-only steps live in
# scripts/release-swift.sh.
#   scripts/ci/tests/release-swift-test.sh
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
# shellcheck source=SCRIPTDIR/../../release-swift-lib.sh
source scripts/release-swift-lib.sh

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
has() { if grep -qF -- "$2" <<<"$1"; then echo yes; else echo no; fi; }

sum=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef

# --- versions --------------------------------------------------------------------------------
for v in 0.1.0 1.2.3 10.20.30 0.1.0-rc.1 2.0.0-beta; do
  check "version $v is accepted" yes "$(ok release_valid_version "$v")"
done
for v in "" v0.1.0 0.1 1 0.1.0.0 01.2.3 "0.1.0 " "0.1.0;rm" 0.1.0- a.b.c; do
  check "version '$v' is rejected" no "$(ok release_valid_version "$v")"
done

# --- checksums -------------------------------------------------------------------------------
check "a 64-hex checksum is accepted" yes "$(ok release_valid_checksum "$sum")"
check "uppercase hex is rejected (swift prints lowercase)" no "$(ok release_valid_checksum "$(tr a-f A-F <<<"$sum")")"
check "63 hex is rejected" no "$(ok release_valid_checksum "${sum:1}")"
check "65 hex is rejected" no "$(ok release_valid_checksum "${sum}0")"
check "non-hex is rejected" no "$(ok release_valid_checksum "${sum:1}g")"
check "empty is rejected" no "$(ok release_valid_checksum "")"

# --- asset URL -------------------------------------------------------------------------------
check "asset url" "https://github.com/djt358/tonalkit/releases/download/v0.1.0/Tonalkit.xcframework.zip" \
  "$(release_asset_url 0.1.0)"

# --- the manifest ----------------------------------------------------------------------------
pkg="$(release_render_package 0.1.0 "$sum")"
check "renders" yes "$( [[ -n "$pkg" ]] && echo yes || echo no )"
check "tools version is the first line" "// swift-tools-version: 5.9" "$(head -n 1 <<<"$pkg")"
check "names the release url" yes "$(has "$pkg" 'url: "https://github.com/djt358/tonalkit/releases/download/v0.1.0/Tonalkit.xcframework.zip"')"
check "names the checksum" yes "$(has "$pkg" "checksum: \"$sum\"")"
check "binary target is TonalkitFFI (the generated Swift imports it)" yes "$(has "$pkg" 'name: "TonalkitFFI"')"
check "product is Tonalkit" yes "$(has "$pkg" '.library(name: "Tonalkit", targets: ["Tonalkit"])')"
check "Swift target is the bindings directory" yes "$(has "$pkg" 'path: "swift/TonalkitSmoke/Sources/Tonalkit"')"
check "links iconv" yes "$(has "$pkg" '.linkedLibrary("iconv")')"
check "links Security" yes "$(has "$pkg" '.linkedFramework("Security")')"
check "iOS 17" yes "$(has "$pkg" '.iOS(.v17)')"
check "no local path to an xcframework" no "$(has "$pkg" 'Frameworks/Tonalkit.xcframework')"
check "deterministic" "$pkg" "$(release_render_package 0.1.0 "$sum")"
check "version changes only the header tag and the url" "2" \
  "$(diff <(echo "$pkg") <(release_render_package 0.2.0 "$sum") | grep -c '^<')"

check "bad version renders nothing and fails" "no|" \
  "$(ok release_render_package v0.1.0 "$sum")|$(release_render_package v0.1.0 "$sum" 2>/dev/null || true)"
check "bad checksum renders nothing and fails" "no|" \
  "$(ok release_render_package 0.1.0 nope)|$(release_render_package 0.1.0 nope 2>/dev/null || true)"

echo "release-swift tests: $pass passed, $fail failed"
((fail == 0))
