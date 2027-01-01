# Developing tonalkit

The practical guide: what's where, how to build and test it, and how each front end is used. The [README](../README.md) is the overview; [CONTRIBUTING](../CONTRIBUTING.md) has setup, local CI and conventions. The library was formerly named `tonekit` ([R126](decisions.md)).

## Where things stand

P0 is built. The Rust library, the CLI, the Swift and Python bindings and the
evaluation harness are done and tested on Linux, and the Swift package builds and passes its tests on
the iOS Simulator ([`docs/ios-verification.md`](ios-verification.md)). Still to come: a run on a
physical iPhone, and the P0 gate on real recordings ([`harness/corpus/PROTOCOL.md`](../harness/corpus/PROTOCOL.md)). Scores are
uncalibrated seeds until P1. The design is in
[`docs/superpowers/specs/`](superpowers/specs/2026-09-28-tone-assessment-design.md), the plan
in [`docs/superpowers/plans/`](superpowers/plans/2026-09-28-tonekit-p0.md), and the choices
made along the way in [`docs/decisions.md`](decisions.md).

## Scope

The privacy limits and the misuse boundary are in the [README](../README.md#-misuse-boundary).


- Input is 16 kHz mono PCM. Everything runs locally: there is no network access. tonalkit keeps no
  audio: it returns results and drops the samples; apps should discard recordings unless the user
  explicitly saves a clip (spec §11.3).
- The output is a distance and a likelihood, not a classification, plus advice such as "start
  higher".
- Languages, accents and speaker styles are data (packs), not code.
- The core crates are pure functions with no threads, filesystem, clock or randomness.

## Data and licensing

- Code is `MIT OR Apache-2.0` ([`LICENSE-MIT`](../LICENSE-MIT), [`LICENSE-APACHE`](../LICENSE-APACHE)).
- [`deny.toml`](../deny.toml) enforces the dependency policy: permissive licenses only (MPL-2.0 for
  the UniFFI crates), no GPL, LGPL, AGPL or SSPL, and no network or TLS crates.
- [`data-register.csv`](../data-register.csv) lists every data source and its terms. Synthetic or TTS
  audio is never used to fit shipped calibration. Every data file of a shipped pack (the pack
  TOML and its calibration) is listed in that pack's `PROVENANCE.toml`, which `tkh provenance`
  checks against the register, and the gate verdict is only issued over real recordings the
  register allows.

## Layout

| Path | Contents |
|---|---|
| `crates/tonalkit-core` | Plain data types shared by every crate |
| `crates/tonalkit-f0` | f0 and energy tracks: the pYIN provider, subharmonic and octave repair, signal-quality checks |
| `crates/tonalkit-segment` | Speech region, syllable nuclei and candidate syllable boundaries |
| `crates/tonalkit-shape` | Speaker register, Chao-scale normalisation, tone-shape extraction, style fitting |
| `crates/tonalkit-pack` | Language packs: TOML schema, loading, validation, context-dependent expected shapes |
| `crates/tonalkit-decode` | Closed-set candidate decoding and the open per-syllable tone lattice |
| `crates/tonalkit-fuse` | Evidence fusion into calibrated probabilities, and the utterance assessment |
| `crates/tonalkit-nn` | Neural tone evidence: the `tone-cnn-v1` forward pass from safetensors weights, bit-identical on native and WASM (R139), and its input features from an analysis (R141); not yet wired into fusion |
| `crates/tonalkit` | The facade: `analyze` once, then `decode`, `lattice`, `assess` or `explain` |
| `crates/tonalkit-cli` | The `tonalkit` command line, for quick local checks on WAV files |
| `crates/tonalkit-ffi` | UniFFI bindings: the Swift API, built for iOS |
| `crates/tonalkit-py` | PyO3 bindings: the same library for Python, JSON in and JSON out |
| `crates/tonalkit-wasm` | wasm-bindgen bindings: the same library for the browser and Node, JSON in and JSON out |
| `crates/tonalkit-testkit` | Dev-only deterministic synthetic voiced audio with exact f0 ground truth |
| `packs/` | Language packs as data: the pack TOML, its calibration JSON and a `PROVENANCE.toml` per pack |
| `harness/` | The Python evaluation harness (`tkh`): corpus manifest, gate metrics, synthetic tests, f0 bakeoff |
| `scripts/` | Build and check scripts for the iOS XCFramework, the generated Swift bindings and the WebAssembly module |
| `swift/` | The SwiftPM package that wraps the XCFramework, with the Swift tests |
| `fixtures/` | A shared spoken example, and the assessment and explanation every front end must reproduce |
| `third_party/pyin` | pyin 1.2.0, vendored with its C FFI left out on wasm32 ([R127](decisions.md)) |
| `docs/` | Design spec, plan, prior-art research, [decisions](decisions.md) and iOS verification |

## Build and test

Rust 1.85 or newer (`rust-toolchain.toml` asks for stable):

```sh
cargo build --workspace
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo deny check        # the dependency policy in deny.toml
```

`scripts/ci-local.sh` runs everything CI runs, locally (`--changed` for just what your diff needs,
`help` for the flags); see [`CONTRIBUTING.md`](../CONTRIBUTING.md#before-you-open-a-pull-request).

## Command line

```sh
cargo run --release -p tonalkit-cli -- assess --pack packs/cmn/cmn.toml \
  --tones "4 1 3" fixtures/spoken-413.wav          # one row per syllable, then the utterance
cargo run --release -p tonalkit-cli -- lattice --pack packs/cmn/cmn.toml fixtures/spoken-413.wav
```

Both commands take `--calib` (default: `<pack stem>.calib.json` beside the pack, if it exists),
`--accent` and `--json`; `assess` also takes `--labels`, `--distractor` and `--compare-accent`.
Input is a 16 kHz mono WAV, PCM16 or 32-bit float (`tkh ingest` converts recordings).

## Swift and iOS

`tonalkit-ffi` exports the library to Swift through UniFFI. `scripts/build-xcframework.sh` (macOS
with Xcode) builds the static libraries for the device and the Apple-silicon Simulator, generates
the bindings and packages `build/Tonalkit.xcframework` into the Swift package in
`swift/TonalkitSmoke`. [`docs/ios-verification.md`](ios-verification.md) is the checklist for
building it and running the Swift tests on the iOS Simulator. On Linux,
`scripts/check-swift-bindings.sh` checks the generated API.

### Releasing for Swift

An app that can't see a Mac's checkout (a cloud builder, or any project that should not point at
a local path) depends on a release by URL instead: `https://github.com/djt358/tonalkit` at a
`v*` tag, product `Tonalkit`. Release tags carry a root `Package.swift` whose binary target is
the zipped XCFramework attached to the GitHub release (by URL and SHA-256 checksum), plus the
generated bindings from the same build. `main` has neither.

```sh
scripts/release-swift.sh 0.1.0            # build, zip, checksum, commit + tag on release/v0.1.0
scripts/release-swift.sh 0.1.0 --publish  # the same, then push, create the release, check the asset
```

Without `--publish` nothing leaves the machine; the script prints the push and `gh release`
commands and how to undo. The manifest it renders is tested on Linux by
`scripts/ci/tests/release-swift-test.sh`.

## Python

`crates/tonalkit-py` builds the `tonalkit_py` module with maturin. Every function takes and returns
JSON text in the same serde format as the CLI and the Swift package, so the numbers are the same:

```python
import tonalkit_py
analysis = tonalkit_py.analyze(pcm, 16_000)                                    # 16 kHz mono floats
assessed = tonalkit_py.assess(analysis, pack_toml, calib_json, request_json)   # "tonalkit.assessment.v1"
```

`analyze`, `decode`, `lattice` and `assess` are documented in `crates/tonalkit-py/tonalkit_py.pyi`.
The harness depends on the module, so `uv sync` in `harness/` builds it (it needs a Rust
toolchain).

## WebAssembly

`crates/tonalkit-wasm` builds the engine for the browser (it runs on the device; audio never leaves
it). `scripts/build-wasm.sh OUT_DIR [--target web|nodejs]` needs `rustup target add
wasm32-unknown-unknown` and the wasm-bindgen-cli version `Cargo.lock` pins (`--check` says which),
and runs `wasm-opt -Oz` when binaryen is installed (CI pins binaryen with
`scripts/install-binaryen.sh` and tests the optimised module it deploys). The module is `tonalkit_wasm.js` plus
`tonalkit_wasm_bg.wasm`, and mirrors the Python functions, with failures thrown as an `Error`:

```js
import init, { analyze, explain } from "./tonalkit_wasm.js";
await init();
const analysis = analyze(pcm, 16000);                                    // Float32Array, 16 kHz mono
const shown = explain(analysis, packToml, calibJson, requestJson);       // "tonalkit.explain.v1"
```

`explain` takes `assess`'s request and returns what a readout draws: the pitch track in Chao, and
per syllable its span, the contour it was judged on, the target contour in context, and `assess`'s
grades ([R128](decisions.md)). `scripts/ci-local.sh wasm` checks that Node reproduces
`fixtures/spoken-413.assessment.json` and `fixtures/spoken-413.explain.json`; `scripts/ci-local.sh
site` runs tonalkit.tech (`site/`) end to end on it.

## Evaluation harness

From `harness/` (`uv sync --locked`, then `uv run tkh <command>`):

| Command | What it does |
|---|---|
| `tkh ingest DIR` | Convert recordings to 16 kHz mono float32 WAV |
| `tkh eval` | Grade a corpus manifest and write the gate report (S1, leave-one-pair-out). Only real recordings allowed by `data-register.csv` earn a PASS or FAIL: anything else is reported as `NOT A GATE`, or `SMOKE (synthetic)` with `--allow-synthetic` |
| `tkh synth`, `tkh adversary` | Synthetic perturbations of correct clips (WORLD resynthesis), and a random search for false accepts and rejects. Tests and diagnostics only; never used to fit calibration |
| `tkh bakeoff` | pYIN against SwiftF0 as the runtime f0: accuracy under noise, and the gate |
| `tkh pull` | Fetch volunteer bundles from the private R2 bucket into the data root's `inbox/`; `--intake` takes them in ([R135](decisions.md)) |
| `tkh rate make`, `tkh rate import` | A blind batch for a second native rater (a page and its clips to send privately), and the answers read back as agreement with the corpus's labels ([R133](decisions.md)); disagreements come first in `tkh review` as flags to listen again ([R138](decisions.md)) |
| `tkh nn export`, `tkh nn train`, `tkh nn eval` | The neural tone model's offline pipeline ([R141](decisions.md)): per-syllable features from tonalkit's own analysis with the fitted templates' answer on each syllable, a deterministic numpy `tone-cnn-v1` on calib speakers (synthetic rows only with `--allow-synthetic`), and the weights, run by the Rust forward pass, against the templates on held-out speakers. See below |
| `tkh provenance` | Check every pack's `PROVENANCE.toml` against `data-register.csv`: each data file in a pack must be listed and each source cleared |

### Training the neural tone model

After the native baseline (`scripts/native_baseline.py`) has adapted AISHELL-3 and fitted a pack,
from `harness/`, everything under the data root:

```sh
D=~/tonekit-data; B=$D/reports/native-baseline
uv run tkh nn export --data $D --select aishell3 --pack $B/fitted.toml --out $D/nn/aishell3 --jobs 8
uv run tkh nn train $D/nn/aishell3 --out $D/nn/models/real
uv run tkh nn eval $D/nn/aishell3 --model $D/nn/models/real --report $D/reports/nn/real.md
```

To read the volunteer gate with the model's evidence fused ([R142](decisions.md)), at a few given
weights (a diagnostic: none is fitted yet):

```sh
uv run python scripts/neural_gate_sweep.py --neural $D/nn/models/real --out $D/reports/nn/gate-sweep -- \
  --data $D --select volunteers-s05-v1 --pack ../packs/cmn/cmn.toml --register-from rolling
```

`tkh nn export` writes the widest feature set (`full`: ±2 syllables of context and two spectral
channels, [R150](decisions.md)); `tkh nn train --features v1|spectral|context2|full` trains any of
them from that one export, so an ablation reads every arm on the same rows. Pass the models to one
`tkh nn eval`, the baseline first: the report gives each one's difference from it.

To see what caps a model before tuning it ([R151](decisions.md)), `tkh nn diagnose EXPORT --model DIR --report
PATH --suspects clips.txt` slices its errors and lists clips for a rater; `tkh rate make --corpus
aishell3 --rater CODE --clips clips.txt` makes the batch, and after `tkh rate import`, `tkh nn
diagnose ... --rated <batch dir>` reads the answers against each kind of error.

To test the engine's spans directly ([R152](decisions.md)): `tkh nn align-prep --select ... --transcripts
<data_aishell3> --out DIR` writes a corpus for the Montreal Forced Aligner, `mfa align` writes its
TextGrids, `tkh nn export ... --spans-from <textgrids>` cuts syllables at them, and `tkh nn spans
ENGINE_EXPORT ALIGNED_EXPORT --engine-model A --aligned-model B` compares the two on the same rows.
`harness/scripts/gate_sweep_breakdown.py` splits a gate sweep's change by speaker and into
within-pair against cross-pair separation.
`harness/scripts/tone_flat_dictionary.py` writes a dictionary with every tone the same, for an
alignment that cannot place boundaries by tone ([R153](decisions.md)).
`tkh nn segtune --select aishell3:calib --select aishell3:dev --textgrids <tone-flat grids> --out DIR`
tunes the engine's nucleus and decode settings toward those boundaries and writes
`DIR/segmentation.json`; `--params FILE --select aishell3:heldout` scores a setting once. Pass
the file to `tkh nn export --segmentation` to retrain on the tuned spans, and to `tkh eval
--segmentation` to check the volunteer gate ([R154](decisions.md)). The synthetic drill tables
read it too: `TONALKIT_SEGMENTATION=DIR/segmentation.json cargo test --release -p tonalkit --test
fluent_sweep -- --ignored --nocapture` (and `--test first_take`).

Each epoch prints train accuracy (on a fixed sample) beside dev accuracy: close together means the
model underfits, far apart that it overfits. `--width 2` doubles every channel count to test
capacity ([R147](decisions.md)); it trains about four times slower.

`--mix mixed --allow-synthetic` (with an export made with `--allow-synthetic`) trains the
ablation runs; pass every model to one `tkh nn eval` to read them side by side. The model reaches
fusion only after it clears R139's bar there and on the volunteer gate.

The recording protocol and the manifest format are in `harness/corpus/PROTOCOL.md`. Run the
harness tests with `uv run pytest`.

## Decisions

The design choices that shaped behaviour and data, with their reasons and what each costs if it
turns out wrong, are in [`docs/decisions.md`](decisions.md). Code comments cite them as `R<n>`.

