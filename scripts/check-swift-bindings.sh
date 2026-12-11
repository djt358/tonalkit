#!/usr/bin/env bash
# Generates the Swift bindings from a host build of tonalkit-ffi (UniFFI library mode) into
# build/swift/ and checks that the generated API is what the Swift package and its tests expect.
#
# Runs on Linux and macOS and needs no Swift toolchain, so CI can run it on every push. It proves
# that the bindings generate and have the right shape; it cannot prove that the Swift compiles or
# that the XCFramework links (it does check that no declared FFI symbol is missing from the static
# library): that is scripts/build-xcframework.sh plus the iOS Simulator tests.
#
# Usage: scripts/check-swift-bindings.sh
set -euo pipefail

cd "$(dirname "$0")/.."
root=$PWD
target_dir=${CARGO_TARGET_DIR:-$root/target}
out=$root/build/swift
ffi_module=TonalkitFFI  # keep in step with crates/tonalkit-ffi/uniffi.toml

fail() { echo "check-swift-bindings: $*" >&2; exit 1; }

case "$(uname -s)" in
    Darwin) lib=$target_dir/debug/libtonalkit_ffi.dylib ;;
    *) lib=$target_dir/debug/libtonalkit_ffi.so ;;
esac

echo "==> building tonalkit-ffi (host, with the bindings generator)"
cargo build --locked -p tonalkit-ffi --features cli
[ -f "$lib" ] || fail "expected $lib after the build"

echo "==> generating Swift bindings into ${out#"$root"/}"
rm -rf "$out"
"$target_dir/debug/uniffi-bindgen-swift" \
    --swift-sources --headers --modulemap \
    --module-name "$ffi_module" --modulemap-filename module.modulemap \
    --metadata-no-deps --config crates/tonalkit-ffi/uniffi.toml \
    "$lib" "$out"

echo "==> checking the generated API"
# `have FILE PATTERN`: the extended regex PATTERN matches in FILE.
have() {
    grep -Eq -- "$2" "$out/$1" || fail "$1 lacks: $2"
}

# One Swift file, one header per UniFFI crate, and one module map that lists all three headers.
for crate in tonalkit_core tonalkit tonalkit_ffi; do
    [ -f "$out/$crate.swift" ] || fail "missing $crate.swift"
    [ -f "$out/${crate}FFI.h" ] || fail "missing ${crate}FFI.h"
    have module.modulemap "header \"${crate}FFI.h\""
    # Every Swift file imports the ONE shared C module: the converters cross files with a
    # RustBuffer, which must be the same type on both sides.
    have "$crate.swift" "^import $ffi_module\$"
    [ "$(grep -Ec '^import [A-Za-z_]+FFI$' "$out/$crate.swift")" = 1 ] ||
        fail "$crate.swift imports more than one FFI module"
done
have module.modulemap "^module $ffi_module \\{"

# The functions and the Pack class (tonalkit_ffi.swift).
have tonalkit_ffi.swift 'public func analyze\(pcm: \[Float\], sampleRate: UInt32, register: Register\? = nil, externalF0: F0Track\? = nil\)[[:space:]]*throws[[:space:]]*-> Analysis'
have tonalkit_ffi.swift 'public func decode\(analysis: Analysis, pack: Pack, grading: GradingTarget, candidates: \[Candidate\]\)[[:space:]]*throws[[:space:]]*-> DecodeResult'
have tonalkit_ffi.swift 'public func lattice\(analysis: Analysis, pack: Pack, grading: GradingTarget\)[[:space:]]*throws[[:space:]]*-> ToneLattice'
have tonalkit_ffi.swift 'public func assess\(analysis: Analysis, pack: Pack, request: AssessRequest\)[[:space:]]*throws[[:space:]]*-> UtteranceAssessment'
have tonalkit_ffi.swift '^open class Pack: PackProtocol'
have tonalkit_ffi.swift 'public static func fromToml\(packToml: String, calibJson: String\? = nil\)[[:space:]]*throws[[:space:]]*-> Pack'
have tonalkit_ffi.swift 'func lect\(\)[[:space:]]*-> Lect'
have tonalkit_ffi.swift 'func baseAccent\(\)[[:space:]]*-> AccentId'
have tonalkit_ffi.swift 'func inventory\(\)[[:space:]]*-> \[ToneId\]'
# The rolling register (ruling R111): carried from utterance to utterance by the app.
have tonalkit_ffi.swift 'public func rollRegister\(previous: RollingRegister\?, analysis: Analysis, assessment: UtteranceAssessment, pack: Pack, params: RollingParams\? = nil\)[[:space:]]*throws[[:space:]]*-> RollingRegister'
have tonalkit_ffi.swift 'func rollingParams\(\)[[:space:]]*-> RollingParams'
# Its four-number form (ruling R120): the app keeps only a Register.
have tonalkit_ffi.swift 'public func rollRegisterLite\(previous: Register\?, analysis: Analysis, assessment: UtteranceAssessment, pack: Pack, params: RollingParams\? = nil\)[[:space:]]*throws[[:space:]]*-> Register'

# The request (tonalkit.swift).
have tonalkit.swift '^public struct AssessRequest'
have tonalkit.swift 'public var compareAccents: \[AccentId\]'

# The shared types, the error and the four ids (tonalkit_core.swift).
for name in Analysis F0Track F0Frame Register Candidate ToneTarget GradingTarget \
    UtteranceAssessment SyllableAssessment DecodeResult ToneLattice RollingRegister RollingParams; do
    have tonalkit_core.swift "^public struct $name: "
done
have tonalkit_core.swift 'public var pool: \[Double\]'
have tonalkit_core.swift 'public var halfLifeS: Float\?'
have tonalkit_core.swift 'public var maxShare: Float\?'
for name in Measured MeasureIssue DeltaKind Evidence EvidenceKind RegisterSource; do
    have tonalkit_core.swift "^public enum $name: "
done
# `public` and `enum` are on separate lines in the generated error.
have tonalkit_core.swift '^enum AssessError: Swift.Error'
have tonalkit_core.swift 'case UnsupportedSampleRate\(got: UInt32'
have tonalkit_core.swift 'case Pack\(message: String'
have tonalkit_core.swift 'case InvalidRequest\(message: String'
have tonalkit_core.swift 'case TooLong\(seconds: Float, max: Float'
# The two issues a caller sees for input that was not usable as given.
have tonalkit_core.swift 'case invalidRegister'
have tonalkit_core.swift 'case invalidEvidence'
# A syllable nothing could hold, one with no pitch, and one whose pitch gives way to creak
# (rulings R102, R103, R108): an exhaustive Swift `switch` over MeasureIssue must handle them (the
# smoke test has one).
have tonalkit_core.swift 'case noNucleus'
have tonalkit_core.swift 'case unpitched'
have tonalkit_core.swift 'case creakyTail'
# The analysis's sonority track (ruling R102).
have tonalkit_core.swift 'public var sonority: \[Float\]'
# The smoke test's exhaustive switch handles every MeasureIssue case the bindings have. Swift does
# not compile here, so this is the check that runs on every push.
smoke=swift/TonalkitSmoke/Tests/TonalkitSmokeTests/SmokeTests.swift
issues=$(awk '/^public enum MeasureIssue: /{on=1; next} on && /^}/{exit} on && /^ *case [a-zA-Z]+ *$/{print $2}' "$out/tonalkit_core.swift")
[ -n "$issues" ] || fail "tonalkit_core.swift: no MeasureIssue cases found"
for issue in $issues; do
    grep -Eq "case \.$issue:" "$smoke" || fail "$smoke: the MeasureIssue switch lacks case .$issue"
done
for id in Lect AccentId ToneId CandidateId; do
    have tonalkit_core.swift "^public typealias $id = String\$"
done
have tonalkit_core.swift 'public var pCorrect: Float'
have tonalkit_core.swift 'public var intendedRank: UInt32'
have tonalkit_core.swift 'public var overall: Float\?'

# The three headers and the module map are one clang module: this is what Swift's `import
# TonalkitFFI` sees inside the XCFramework. (Linux clang has no Darwin module, so drop that line.)
if command -v clang >/dev/null; then
    echo "==> checking that the headers form one clang module"
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    cp "$out"/*.h "$tmp/"
    if [ "$(uname -s)" = Darwin ]; then
        cp "$out/module.modulemap" "$tmp/module.modulemap"
    else
        grep -v 'use "Darwin"' "$out/module.modulemap" >"$tmp/module.modulemap"
    fi
    printf '#include "tonalkit_coreFFI.h"\n#include "tonalkitFFI.h"\n#include "tonalkit_ffiFFI.h"\nRustBuffer f(RustBuffer b) { return b; }\n' >"$tmp/t.c"
    clang -fmodules -fmodules-cache-path="$tmp/cache" -fmodule-map-file="$tmp/module.modulemap" \
        -I"$tmp" -fsyntax-only -x c "$tmp/t.c" || fail "the headers and module map do not compile as one module"
else
    echo "==> (no clang here: skipping the module map check)"
fi

echo "==> checking that the static library defines every function the headers declare"
scripts/check-ffi-symbols.sh "$target_dir/debug/libtonalkit_ffi.a" "$out"

echo "OK: Swift bindings generated in ${out#"$root"/} and have the expected API"
