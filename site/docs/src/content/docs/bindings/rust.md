---
title: Rust
description: The tonalkit crate, the engine every other binding wraps.
sidebar:
  order: 1
---

The `tonalkit` crate is the facade: `analyze` once, then `decode`, `lattice`, `assess`, `explain`
or `roll_register`. It uses no threads, filesystem, clock or randomness, so it is safe anywhere,
and the same input always gives the same output. Rust 1.85 or newer.

## Install

Not on crates.io yet. Depend on the repository:

```toml
[dependencies]
tonalkit = { git = "https://github.com/djt358/tonalkit" }
```

## Use

```rust
use tonalkit::{analyze, assess, LanguagePack};

let pack = LanguagePack::from_toml(&pack_toml, Some(&calib_json))?;
let analysis = analyze(&pcm, 16_000, None, &Default::default())?;
let graded = assess(&analysis, &pack, &request)?;
```

The whole program, with the request built out, is the [quickstart](/docs/quickstart/) example,
`crates/tonalkit/examples/grade_word.rs`. API docs: `cargo doc -p tonalkit --open`.

Every type serialises with serde in the format the other bindings speak as JSON, so a result from
Rust and one from Python or the browser are interchangeable.

## Errors

Everything returns `Result<_, AssessError>`: `EmptyAudio`, `UnsupportedSampleRate`,
`UnknownTone`, `DuplicateCandidate`, `EvidenceLengthMismatch`, `Pack` (a pack that can't be loaded
or used as asked) and `InvalidRequest`. `LanguagePack::from_toml` returns a `PackError`.
