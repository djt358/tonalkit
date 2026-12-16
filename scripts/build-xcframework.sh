#!/usr/bin/env bash
# Builds tonalkit for iOS and packages it for the Swift package in swift/TonalkitSmoke:
#
#   1. Rust static libraries (ios profile: fat LTO, R145) for the device (aarch64-apple-ios) and
#      the simulator on Apple silicon (aarch64-apple-ios-sim) and on Intel (x86_64-apple-ios); the
#      two simulator libraries are merged with `lipo` into one universal library (R146). The
#      device library must be within the spec's 2 MB budget (scripts/check-lib-size.sh).
#   2. Swift bindings, C headers and a module map, generated from a built library (UniFFI library
#      mode) by the pinned `uniffi-bindgen-swift`.
#   3. build/Tonalkit.xcframework (`xcodebuild -create-xcframework`).
#   4. The XCFramework, the generated Swift and the test resources copied into swift/TonalkitSmoke.
#
# macOS with Xcode only. Safe to re-run: every output is rebuilt from scratch. Nothing generated
# is committed (build/ and the copied files are git-ignored).
#
# Usage: scripts/build-xcframework.sh
#   IPHONEOS_DEPLOYMENT_TARGET  minimum iOS version of the Rust objects (default 17.0, the
#                               Swift package's platform)
set -euo pipefail

cd "$(dirname "$0")/.."
root=$PWD
build=$root/build
pkg=$root/swift/TonalkitSmoke
ffi_module=TonalkitFFI   # keep in step with crates/tonalkit-ffi/uniffi.toml and Package.swift
targets=(aarch64-apple-ios aarch64-apple-ios-sim x86_64-apple-ios)
sim_targets=(aarch64-apple-ios-sim x86_64-apple-ios)  # lipo'd into one simulator slice
profile=ios   # Cargo.toml [profile.ios]: release + fat LTO, one codegen unit (R145)

step() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nbuild-xcframework: %s\n' "$*" >&2; exit 1; }

lib() { printf '%s/%s/%s/libtonalkit_ffi.a' "$target_dir" "$1" "$profile"; }

# ---- prerequisites -------------------------------------------------------------------------

step "checking prerequisites"
[ "$(uname -s)" = Darwin ] ||
    fail "this script needs macOS and Xcode. On Linux, scripts/check-swift-bindings.sh checks what can be checked."
command -v xcodebuild >/dev/null ||
    fail "xcodebuild not found. Install Xcode, then run: sudo xcode-select -s /Applications/Xcode.app"
command -v xcrun >/dev/null || fail "xcrun not found. Install Xcode."
command -v cargo >/dev/null || fail "cargo not found. Install Rust from https://rustup.rs"
command -v rustup >/dev/null || fail "rustup not found. Install Rust from https://rustup.rs"
for sdk in iphoneos iphonesimulator; do
    xcrun --sdk "$sdk" --show-sdk-path >/dev/null 2>&1 ||
        fail "the $sdk SDK is missing. Open Xcode once to finish installing it (Settings > Components), then re-run."
done
xcodebuild -version | sed 's/^/    /'
echo "    $(rustc --version)"

export IPHONEOS_DEPLOYMENT_TARGET=${IPHONEOS_DEPLOYMENT_TARGET:-17.0}
echo "    IPHONEOS_DEPLOYMENT_TARGET=$IPHONEOS_DEPLOYMENT_TARGET"

target_dir=${CARGO_TARGET_DIR:-}
if [ -z "$target_dir" ]; then
    target_dir=$(cargo metadata --no-deps --format-version 1 |
        sed -n 's/.*"target_directory":"\([^"]*\)".*/\1/p')
fi
[ -n "$target_dir" ] || fail "could not work out cargo's target directory (set CARGO_TARGET_DIR)"

# ---- 1. Rust static libraries --------------------------------------------------------------

step "adding the Rust targets and llvm-tools (a no-op when already installed)"
rustup target add "${targets[@]}"
# rustc's own llvm-nm, for check-ffi-symbols.sh: Xcode's nm can be older than rustc's LLVM.
rustup component add llvm-tools

mkdir -p "$build"
for triple in "${targets[@]}"; do
    step "building libtonalkit_ffi.a for $triple ($profile profile)"
    # `cargo rustc --crate-type staticlib` builds just the static library. `cargo build` would
    # also link the cdylib, which iOS does not need. The log keeps rustc's note on which system
    # libraries the static library needs at link time.
    cargo rustc --locked -p tonalkit-ffi --lib --profile "$profile" --target "$triple" --crate-type staticlib \
        -- --print native-static-libs 2>&1 | tee "$build/rustc-$triple.log"
    [ -f "$(lib "$triple")" ] ||
        fail "expected $(lib "$triple") after the build"
done
echo
echo "    system libraries the static library needs (Package.swift links iconv, Security and Foundation;"
echo "    if this list names others, add them to linkerSettings there):"
grep -h 'native-static-libs' "$build/rustc-aarch64-apple-ios.log" | sed 's/^/    /' ||
    echo "    (no note this time: cargo reused an earlier build; touch crates/tonalkit-ffi/src/lib.rs to see it)"

# ---- 2. Swift bindings, headers, module map ------------------------------------------------

step "building the bindings generator (host)"
cargo build --locked -p tonalkit-ffi --features cli --bin uniffi-bindgen-swift
bindgen=$target_dir/debug/uniffi-bindgen-swift
[ -x "$bindgen" ] || fail "expected $bindgen after the build"

step "generating Swift bindings, headers and module map (library mode)"
rm -rf "$build/swift" "$build/headers"
# Any of the static libraries carries the UniFFI metadata; the simulator one is as good as any.
"$bindgen" \
    --swift-sources --headers --modulemap \
    --module-name "$ffi_module" --modulemap-filename module.modulemap \
    --metadata-no-deps --config crates/tonalkit-ffi/uniffi.toml \
    "$(lib aarch64-apple-ios-sim)" "$build/swift"
ls "$build/swift" | sed 's/^/    /'
compgen -G "$build/swift/*.swift" >/dev/null ||
    fail "uniffi-bindgen-swift generated no Swift from $(lib aarch64-apple-ios-sim)"
for swift in "$build"/swift/*.swift; do
    grep -q "^import $ffi_module\$" "$swift" ||
        fail "$(basename "$swift") does not import $ffi_module: is crates/tonalkit-ffi/uniffi.toml being read?"
done

# The XCFramework's Headers/: the three C headers and the module map, nothing else.
mkdir -p "$build/headers"
cp "$build"/swift/*.h "$build/swift/module.modulemap" "$build/headers/"

# ---- 3. XCFramework ------------------------------------------------------------------------

step "checking that both libraries define every function the headers declare"
for triple in "${targets[@]}"; do
    scripts/check-ffi-symbols.sh "$(lib "$triple")" "$build/headers"
done

step "checking the device library against the 2 MB size budget (R145)"
scripts/check-lib-size.sh "$(lib aarch64-apple-ios)" ||
    fail "the device library is over the spec's 2 MB budget; see docs/ios-verification.md (Library size)"

step "merging the simulator libraries (${sim_targets[*]}) with lipo"
sim_lib=$build/sim/libtonalkit_ffi.a
rm -rf "$build/sim"
mkdir -p "$build/sim"
sim_inputs=()
for triple in "${sim_targets[@]}"; do sim_inputs+=("$(lib "$triple")"); done
xcrun lipo -create "${sim_inputs[@]}" -output "$sim_lib"
sim_archs=$(xcrun lipo -archs "$sim_lib")
echo "    $sim_lib: $sim_archs"
for arch in arm64 x86_64; do
    grep -qw "$arch" <<<"$sim_archs" || fail "the simulator library has no $arch slice (lipo -archs: $sim_archs)"
done

step "creating build/Tonalkit.xcframework"
rm -rf "$build/Tonalkit.xcframework"
xcodebuild -create-xcframework \
    -library "$(lib aarch64-apple-ios)" -headers "$build/headers" \
    -library "$sim_lib" -headers "$build/headers" \
    -output "$build/Tonalkit.xcframework"

# ---- 4. The Swift package ------------------------------------------------------------------

step "copying into swift/TonalkitSmoke"
# The XCFramework: SwiftPM wants a binary target inside the package directory.
rm -rf "$pkg/Frameworks/Tonalkit.xcframework"
mkdir -p "$pkg/Frameworks"
cp -R "$build/Tonalkit.xcframework" "$pkg/Frameworks/"

# The generated Swift (three files, one per UniFFI crate).
rm -rf "$pkg/Sources/Tonalkit/Generated"
mkdir -p "$pkg/Sources/Tonalkit/Generated"
cp "$build"/swift/*.swift "$pkg/Sources/Tonalkit/Generated/"

# Test resources: the shared fixture pair and the pack, from their single source of truth.
resources=$pkg/Tests/TonalkitSmokeTests/Fixtures
mkdir -p "$resources"
cp fixtures/spoken-413.wav fixtures/spoken-413.assessment.json "$resources/"
cp packs/cmn/cmn.toml packs/cmn/cmn.calib.json "$resources/"

step "done"
echo "    XCFramework:  build/Tonalkit.xcframework"
echo "    Swift bindings in swift/TonalkitSmoke/Sources/Tonalkit/Generated/"
echo
echo "Next, on the iOS Simulator (see docs/ios-verification.md):"
echo "    cd swift/TonalkitSmoke && xcodebuild test -scheme TonalkitSmoke \\"
echo "        -destination 'platform=iOS Simulator,name=iPhone 15'"
