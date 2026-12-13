---
title: Command line
description: The tonalkit CLI, for quick checks on WAV files.
sidebar:
  order: 5
---

```sh
cargo run --release -p tonalkit-cli -- assess --pack packs/cmn/cmn.toml \
  --tones "4 1 3" fixtures/spoken-413.wav      # one row per syllable, then the utterance
cargo run --release -p tonalkit-cli -- lattice --pack packs/cmn/cmn.toml fixtures/spoken-413.wav
```

Both commands take `--calib` (default: the pack's `.calib.json` beside it, if any), `--accent` and
`--json`; `assess` also takes `--labels`, `--distractor` and `--compare-accent`. Input is a 16 kHz
mono WAV, 16-bit PCM or 32-bit float.
