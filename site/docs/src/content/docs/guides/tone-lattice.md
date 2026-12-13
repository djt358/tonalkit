---
title: Tone lattice
description: Open-set per-syllable tone likelihoods, for recognisers and language models to rescore.
sidebar:
  order: 3
---

`lattice` needs no candidates at all. It returns a `tonalkit.lattice.v1` result: the pack's tone
inventory and prior, and for each tone-bearing unit (roughly, each syllable) its span, a
log-likelihood and posterior for every tone in the inventory, and how well it was measured.

This is the piece that makes tonalkit useful beyond language learning. Speech recognisers for
tonal languages mostly learn tone implicitly and get it wrong on short or isolated words. A
lattice gives a recogniser, or a language model choosing between homophones, explicit tone
evidence to rescore with:

- Combine a recogniser's n-best list with the lattice and pick the reading whose tones fit.
- Feed the per-syllable posteriors to an LLM alongside the transcript.
- Flag syllables where the evidence is weak (`measured` is not `Full`) instead of guessing.

The syllable segmentation is the engine's own. If you already know the syllable count from a
transcript, `decode` with candidates of that length is usually the sharper tool.
