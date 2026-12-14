<div align="center">

# 🎵 tonalkit

**Say a word, see its tone. Open-source lexical tone grading for Mandarin (first), on-device.**
One Rust engine, with the same numbers in Swift, Python and the browser.

[![CI](https://github.com/djt358/tonalkit/actions/workflows/ci.yml/badge.svg)](https://github.com/djt358/tonalkit/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/demo-tonalkit.tech-3b5bdb)](https://tonalkit.tech/demo)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue)](#-licence)
<br>
[![Rust](https://img.shields.io/badge/rust-1.85%2B-orange?logo=rust)](rust-toolchain.toml)
[![Swift](https://img.shields.io/badge/swift-UniFFI%20%C2%B7%20iOS-F05138?logo=swift&logoColor=white)](swift/)
[![Python](https://img.shields.io/badge/python-PyO3-3776AB?logo=python&logoColor=white)](crates/tonalkit-py/)
[![WebAssembly](https://img.shields.io/badge/browser-WebAssembly-654FF0?logo=webassembly&logoColor=white)](crates/tonalkit-wasm/)
[![No network](https://img.shields.io/badge/audio-never%20leaves%20the%20device-555)](#-privacy-and-limits)
[![Status: research preview](https://img.shields.io/badge/status-research%20preview%20%C2%B7%20unfitted%20pack-yellow)](#-status)

[Live demo](https://tonalkit.tech/demo) · [Quickstart](#-quickstart) · [How it works](#-how-it-works) · [Status](#-status) · [Developing](docs/DEVELOPING.md) · [Contributing](CONTRIBUTING.md)

</div>

In Mandarin, pitch changes meaning: **mā** is *mother*, **mà** is *to scold*. Learners and speech
apps need to know not just *which* tone came out, but *how close* it was to the one intended, and
what to change. Pitch trackers exist; speech recognisers mostly flatten tone away. We couldn't
find an open, on-device library that grades tone against a stated target, so we're building one.

<p align="center">
  <img src="docs/images/demo-result-light.png" width="640" alt="The tonalkit demo grading 一杯水 (yì bēi shuǐ): word cards and a record button (or hold Space to talk) on the left; on the right, target tone shapes as wide grey bands, the measured tones as blue lines, and a card per syllable with the tone heard, a match bar and advice such as 'Use more of your range'.">
  &nbsp;
  <img src="docs/images/demo-result-phone-dark.png" width="185" alt="The same result on a phone in dark mode, all on one screen with the record button below the chart.">
</p>
<p align="center"><sub>The <a href="https://tonalkit.tech/demo">live demo</a> on 一杯水 <i>a glass of water</i>, using its built-in sample (a synthetic voice). Click the button or hold Space to record yourself; your recording is analysed in the browser and never uploaded.</sub></p>

## ✨ What it does

- 🎯 **Grades against the target you give it.** Say which tones were meant; get back, per syllable, a distance, a probability it was the intended tone, the tone it most likely heard, and advice: *start higher*, *end lower*, *use more of your range*.
- 🔁 **Analyse once, ask many questions.** Score several candidate readings of the same audio, or emit a per-syllable tone lattice for your own speech recogniser to rescore.
- 🧩 **Tone in context.** You pass the spoken tones (after sandhi); the pack knows how each one sounds in its position, such as the half third tone mid-phrase.
- 📦 **Languages and accents are data.** A pack is a TOML file plus a calibration file. Mandarin (`cmn-standard`, `cmn-TW`) first; seed packs for Cantonese (`yue`), Yorùbá (`yor`) and English intonation (`eng`) show that a new language is a new pack, not new code.
- 📱 **Runs where the audio is.** Pure Rust: no network, threads, clock or randomness in the core. The same numbers on iOS, in Python and in the browser, pinned by a shared fixture.

## ⚡ Quickstart

Try it with no install at **[tonalkit.tech/demo](https://tonalkit.tech/demo)**. To grade a clip from the command line:

```sh
git clone https://github.com/djt358/tonalkit && cd tonalkit
cargo run --release -p tonalkit-cli -- assess \
  --pack packs/cmn/cmn.toml --tones "4 1 3" fixtures/spoken-413.wav
```

Every front end takes 16 kHz mono audio and the same request, and returns the same numbers.

<details open>
<summary><b>🦀 Rust</b></summary>

```toml
[dependencies]
tonalkit = { git = "https://github.com/djt358/tonalkit" }
```

```rust
let pack = tonalkit::LanguagePack::from_toml(&pack_toml, Some(&calib_json))?;
let analysis = tonalkit::analyze(&pcm, 16_000, None, &Default::default())?;
let result = tonalkit::assess(&analysis, &pack, &serde_json::from_str(&request_json)?)?;
```

</details>

<details>
<summary><b>🐦 Swift (iOS)</b></summary>

```swift
import Tonalkit

let pack = try Pack.fromToml(packToml: toml, calibJson: calib)
let analysis = try analyze(pcm: samples, sampleRate: 16_000, register: nil, externalF0: nil)
let result = try assess(analysis: analysis, pack: pack, request: request)
```

Built as an XCFramework with `scripts/build-xcframework.sh` on a Mac, or added by URL from a `v*` release tag (product `Tonalkit`). See [Developing](docs/DEVELOPING.md#swift-and-ios).

</details>

<details>
<summary><b>🐍 Python</b></summary>

```python
import tonalkit_py

analysis = tonalkit_py.analyze(pcm, 16_000)
result = tonalkit_py.assess(analysis, pack_toml, calib_json, request_json)   # JSON in, JSON out
```

</details>

<details>
<summary><b>🌐 JavaScript (WebAssembly)</b></summary>

```js
import init, { analyze, explain } from "./tonalkit_wasm.js";

await init();
const shown = JSON.parse(explain(analyze(pcm, 16000), packToml, calibJson, requestJson));
```

`explain` returns what the demo draws: the pitch track, and per syllable the contour, the target and the grades.

</details>

<details>
<summary><b>📨 The request</b> (the same JSON everywhere)</summary>

```json
{
  "grading": { "accent": "cmn-standard", "style": null, "style_weight": 0.0 },
  "intended": { "id": "intended", "targets": [
    { "tone": "4", "lexical_variants": [], "label": "yi" },
    { "tone": "1", "lexical_variants": [], "label": "bei" },
    { "tone": "3", "lexical_variants": [], "label": "shui" }
  ] },
  "distractors": [], "external": [], "compare_accents": []
}
```

</details>

## 🔬 How it works

```mermaid
flowchart LR
  A[16 kHz mono audio] --> AN[analyze<br/>pYIN f0 · octave repair<br/>syllable nuclei · speaker register]
  AN --> X((Analysis))
  P[Language pack<br/>TOML + calibration] --> D
  X --> D{ask}
  D --> AS[assess<br/>grades + advice]
  D --> DE[decode<br/>best of N readings]
  D --> LA[lattice<br/>per-syllable tone scores]
  D --> EX[explain<br/>what a UI draws]
```

1. **Analyse.** Track pitch (pYIN with octave and subharmonic repair), find the voiced syllable nuclei, and estimate the speaker's register: four numbers about their pitch range, nothing about their voice.
2. **Normalise.** Map each syllable's contour onto the five-level Chao scale for *that speaker*, so a low voice and a high voice are judged by the same shapes.
3. **Compare.** The pack turns each target tone, in context and accent, into an expected shape with tolerances. tonalkit scores the distance, fuses the evidence into probabilities, and phrases the gap as advice.

The design spec is in [`docs/superpowers/specs/`](docs/superpowers/specs/2026-09-28-tone-assessment-design.md), and every choice made along the way, with what it costs if wrong, is in [`docs/decisions.md`](docs/decisions.md).

## 📊 Status

> [!WARNING]
> **Research preview.** The engine is built and tested; the Mandarin pack is not yet fitted. Every number in it is a hand-set seed from published tone shapes ([model card](MODEL_CARD.md)), so scores are indicative, and the demo often says *"Not clearly one tone"* where a fitted pack would commit.

| Area | | Notes |
|---|---|---|
| Rust engine: f0, segmentation, normalisation, decoding, fusion | ✅ | Tested on Linux in CI |
| CLI, Python and WebAssembly bindings | ✅ | All reproduce one shared fixture within 1e-4 |
| Live demo at [tonalkit.tech](https://tonalkit.tech/demo) | ✅ | The real engine in WebAssembly, in your browser |
| Swift bindings (UniFFI) | 🟡 | Builds, and all Swift tests pass, on the iOS Simulator (iPhone 17); not yet run on a physical device |
| Fitted `cmn` pack and the real-speech accuracy gate | 🔜 | Next (P1): fit on consented recordings, check on held-out speakers |
| More languages | 🟡 | Cantonese, Yorùbá and English intonation as unfitted seed packs, in the demo with easy, medium and hard cards; fitting follows Mandarin |

Want to help fit the pack? Recordings come only from volunteers who opt in, under the terms in [`data-register.csv`](data-register.csv) and [`DATA_PROVENANCE.md`](DATA_PROVENANCE.md).

## 🔐 Privacy and limits

- **Audio stays on the device.** No network code in the engine (the dependency policy bans network and TLS crates), and tonalkit keeps no audio: it returns results and drops the samples. The demo has no accounts, analytics or cookies.
- **Synthetic audio never fits shipped calibration**, and every data source is listed with its terms in [`data-register.csv`](data-register.csv).

### 🚧 Misuse boundary

Grading, decoding and accent fit are always relative to **caller-supplied targets and accents**.
tonalkit ships no API or model for identifying a speaker's first language, dialect, origin or
nativeness, and won't accept one. No speaker embeddings, ever: a `Register` is four numbers and a
`StyleProfile` is per-tone mean contours, pitch-shape statistics, not timbre. tonalkit ships the
mechanism for style profiles and no profiles of named people.

## 🗺 Repo at a glance

```
crates/      the engine (core, f0, segment, shape, pack, decode, fuse), its facade,
             the CLI, and the Swift, Python and WebAssembly bindings
packs/       language packs as data: cmn.toml, its calibration, its provenance
site/        tonalkit.tech: the developer page and the live demo
swift/       the Swift package around the XCFramework
harness/     the Python evaluation harness: corpus, gate metrics, f0 bake-off
kit/         the volunteer recording kit
docs/        design spec, decisions, research, and the developer guide
```

Build, test, every binding and the harness: **[docs/DEVELOPING.md](docs/DEVELOPING.md)**.

## 🤝 Contributing

Issues and pull requests are welcome; for anything larger than a small fix, open an issue first.
Start with [CONTRIBUTING.md](CONTRIBUTING.md) (setup, local CI, conventions), then
[docs/DEVELOPING.md](docs/DEVELOPING.md). tonalkit is made by Absurdscale, which builds it for its own language apps and keeps it open because tone is a gap in open speech
tooling for everyone.

## 📜 Licence

Dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your option.
[`deny.toml`](deny.toml) keeps dependencies permissive (plus MPL-2.0 for UniFFI): no GPL, LGPL,
AGPL or SSPL.
