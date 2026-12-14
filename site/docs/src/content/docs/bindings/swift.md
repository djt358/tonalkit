---
title: Swift
description: tonalkit on iOS, through a UniFFI-generated XCFramework.
sidebar:
  order: 2
---

`crates/tonalkit-ffi` exports the library to Swift with UniFFI. The Swift API mirrors Rust's, with
Swift names: `analyze(pcm:sampleRate:register:externalF0:)`, `assess(analysis:pack:request:)`,
`decode`, `lattice`, `rollRegister`, and `Pack.fromToml(packToml:calibJson:)`. Ids such as tones
and accents are plain `String`s. Errors are thrown as `AssessError` or `PackError`.

## Build

On a Mac with Xcode 15+:

```sh
scripts/build-xcframework.sh
```

This builds the static libraries for the device and the Apple-silicon Simulator, generates the
bindings, and packages `Tonalkit.xcframework` into the Swift package in `swift/TonalkitSmoke`. Add
that package to your app, then `import Tonalkit`. iOS 17+.

## Use

```swift
let analysis = try analyze(pcm: pcm, sampleRate: 16_000, register: nil, externalF0: nil)
let graded = try assess(analysis: analysis, pack: pack, request: request)
```

Building the request is in the [quickstart](/docs/quickstart/).

:::note[Verified on the Simulator, not yet on a device]
The XCFramework builds and all 13 Swift tests pass on the iOS Simulator, including the shared
fixture check. The first run on a physical iPhone is still to come; see
[the checklist](https://github.com/djt358/tonalkit/blob/main/docs/ios-verification.md).
:::
