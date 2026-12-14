---
title: Language packs
description: Languages and accents are data. What a pack holds and how to load one.
sidebar:
  order: 2
---

A pack is a TOML file plus an optional calibration JSON, in `packs/<lect>/`. The engine knows
nothing about Mandarin; everything language-specific is in the pack:

- the lect (`cmn`) and its tone inventory (`"1"` to `"5"` for Mandarin);
- accents (`cmn-standard`, and others), each with how every tone is realised, including tone
  changes in context such as the third tone's final dip;
- the calibration: the numbers that turn shape distances into probabilities, and the heard
  threshold.

Load one with `LanguagePack::from_toml(toml, calib)` in Rust or `Pack.fromToml` in Swift, or pass the
texts straight to the Python and WebAssembly functions. Pass no calibration to use the pack's own
seed values.

## Provenance

Every data file in a pack is listed in its `PROVENANCE.toml`, and every source in
`data-register.csv` with its terms; `tkh provenance` checks both. Synthetic or text-to-speech audio
is never used to fit shipped calibration. See
[DATA_PROVENANCE.md](https://github.com/djt358/tonalkit/blob/main/DATA_PROVENANCE.md).

:::note[Every pack is unfitted]
`cmn` (Mandarin), `yue` (Cantonese), `yor` (Yorùbá) and `eng` (English intonation) all ship seed
values, not a fit on real speech. See [Status](/docs/status/).
:::

## A new language

The `yue`, `yor` and `eng` seed packs show that the engine needs no changes for a new language.
Thai, Vietnamese and others need a pack, and recordings to fit it.
If you want to help, [open an issue](https://github.com/djt358/tonalkit/issues) first.
