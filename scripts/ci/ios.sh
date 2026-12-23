#!/usr/bin/env bash
# The iOS build, proven on the Simulator (the local twin of .github/workflows/ios.yml):
# build the XCFramework, then run the Swift tests in swift/TonalkitSmoke against it.
# Logs land in build/. TONALKIT_QUICK_LATENCY=1 gives 5 timed runs instead of the full
# latency measurement (the Mac checklist, docs/ios-verification.md, runs the full one).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
[[ "$(uname -s)" == Darwin ]] || skip "needs macOS (Xcode)"
require "Xcode not installed" xcodebuild -version
require "Rust iOS targets missing: rustup target add aarch64-apple-ios aarch64-apple-ios-sim x86_64-apple-ios" \
  bash -c 'installed=$(rustup target list --installed); for t in aarch64-apple-ios aarch64-apple-ios-sim x86_64-apple-ios; do grep -qx "$t" <<<"$installed" || exit 1; done'

mkdir -p build
scripts/build-xcframework.sh 2>&1 | tee build/build-xcframework.log

cd swift/TonalkitSmoke
# Current Xcodes ship no iPhone 15 Simulator; set TONALKIT_IOS_DESTINATION for another device.
destination="${TONALKIT_IOS_DESTINATION:-platform=iOS Simulator,name=iPhone 17}"
log=../../build/xcodebuild-test.log
export TEST_RUNNER_TONALKIT_QUICK_LATENCY="${TONALKIT_QUICK_LATENCY:-1}"
# SwiftPM names the scheme after the library product; if this Xcode only offers the
# package-wide scheme, use that.
scheme=TonalkitSmoke
grep -Eq '^[[:space:]]+TonalkitSmoke$' <<<"$(xcodebuild -list)" || scheme=TonalkitSmoke-Package
echo "scheme: $scheme"
if ! xcodebuild test -scheme "$scheme" -destination "$destination" 2>&1 | tee "$log"; then
  # The library scheme can be listed yet not testable ("not currently configured for the
  # test action"); the package-wide scheme then still runs the tests.
  [[ "$scheme" == TonalkitSmoke ]] || exit 1
  grep -q 'not currently configured for the test action' "$log" || exit 1
  echo "=== retry: -scheme TonalkitSmoke-Package ===" | tee -a "$log"
  xcodebuild test -scheme TonalkitSmoke-Package -destination "$destination" 2>&1 | tee -a "$log"
fi
grep -E 'measured \[Time|TONALKIT_LATENCY' "$log" | sed 's/^/latency: /' || true
