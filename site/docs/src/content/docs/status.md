---
title: Status
description: What is built, what is verified, and what is not yet.
---

tonalkit is at **P0**: the engine exists and is tested; its Mandarin numbers are not calibrated.
This page is kept honest on purpose. If something here is out of date, please
[open an issue](https://github.com/djt358/tonalkit/issues).

## Built and tested

- The Rust library and the `tonalkit` CLI, tested on Linux.
- Python (PyO3) and WebAssembly bindings. CI checks that the CLI, Python and WebAssembly
  reproduce one shared fixture within 1e-4.
- Swift (UniFFI) on the iOS Simulator: the same fixture check passes there too.
- The [live demo](/demo), running the WebAssembly engine in the browser.

## Not yet

- **Calibration.** The Mandarin pack (`cmn`) ships with unfitted starting values (seeds). Scores
  are plausible on clear speech and often say "not clearly one tone" when they should not. Treat
  `p_correct` as a ranking signal, not a probability, until the pack is fitted.
- **The real-speech gate.** The P0 gate on real recordings
  ([protocol](https://github.com/djt358/tonalkit/blob/main/harness/corpus/PROTOCOL.md)) has not
  produced a verdict yet.
- **iOS on a device.** The Swift bindings build into an XCFramework and pass all 13 Swift tests
  on the iOS Simulator (iPhone 17), matching the shared fixture. They have not run on a physical
  iPhone yet, and Simulator timings say nothing about device speed
  ([checklist](https://github.com/djt358/tonalkit/blob/main/docs/ios-verification.md)).
- **Packages.** Nothing is published to crates.io, PyPI, npm or a Swift package registry. Build
  from source.
- **Languages.** Mandarin is the focus. Cantonese (`yue`), Yorùbá (`yor`) and English intonation
  (`eng`) ship as seed packs, literature values with no fitting, and the demo can try them. They
  are less tested than Mandarin. Packs are data: a new language needs a pack and recordings, not
  engine changes.

## Stability

Before 1.0, any API may change. The JSON schemas carry a version (`tonalkit.assessment.v1`,
`tonalkit.lattice.v1`, `tonalkit.explain.v1`) and a breaking change bumps it. Design decisions and
their costs are recorded in
[docs/decisions.md](https://github.com/djt358/tonalkit/blob/main/docs/decisions.md).
