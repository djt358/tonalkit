// swift-tools-version: 5.9
//
// The iOS Simulator smoke test for tonalkit (Task 12): the Rust library, compiled to an XCFramework,
// called from Swift through the UniFFI-generated bindings.
//
// Everything this package needs beyond what is committed is produced by
// `scripts/build-xcframework.sh` (run it first; it is safe to re-run):
//
//   Frameworks/Tonalkit.xcframework      the Rust static libraries (device + simulator) with the C
//                                       headers and module map for the C module `TonalkitFFI`
//   Sources/Tonalkit/Generated/*.swift   the generated bindings (one file per UniFFI crate)
//   Tests/TonalkitSmokeTests/Fixtures/   the fixture pair and the pack, copied from fixtures/ and
//                                       packs/cmn/. Not named "Resources": a directory with that
//                                       name at the top of an iOS resource bundle makes codesign
//                                       reject the bundle ("bundle format unrecognized").
import PackageDescription

let package = Package(
    name: "TonalkitSmoke",
    platforms: [.iOS(.v17)],
    products: [
        .library(name: "TonalkitSmoke", targets: ["Tonalkit"]),
    ],
    targets: [
        // The C module is called `TonalkitFFI` (its module.modulemap is inside the XCFramework, and
        // the generated Swift does `import TonalkitFFI`).
        .binaryTarget(
            name: "TonalkitFFI",
            path: "Frameworks/Tonalkit.xcframework"
        ),
        // The Swift API: the generated bindings.
        .target(
            name: "Tonalkit",
            dependencies: ["TonalkitFFI"],
            path: "Sources/Tonalkit",
            linkerSettings: [
                // What a Rust static library needs from the platform (rustc's
                // `--print native-static-libs`, which build-xcframework.sh prints).
                .linkedLibrary("iconv"),
                .linkedFramework("Security"),
                .linkedFramework("Foundation"),
            ]
        ),
        .testTarget(
            name: "TonalkitSmokeTests",
            dependencies: ["Tonalkit"],
            resources: [.copy("Fixtures")]
        ),
    ]
)
