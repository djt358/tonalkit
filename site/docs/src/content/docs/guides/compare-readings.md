---
title: Compare readings
description: Score candidate readings of a recording against each other, best first.
sidebar:
  order: 2
---

`decode` answers "which of these did they say?" for a closed set of candidates. Each candidate is
a list of tones, of any syllable count, with an id you choose:

```json
[
  { "id": "ma1", "targets": [{ "tone": "1", "lexical_variants": [], "label": "mā" }] },
  { "id": "ma3", "targets": [{ "tone": "3", "lexical_variants": [], "label": "mǎ" }] }
]
```

The result lists the candidates by log-likelihood ratio (`llr`), best first, each with a
`posterior` and a per-syllable fit. The posteriors are shares of a softmax that also includes a
**null competitor**: `null_posterior` is the share that went to "none of these". A high
`null_posterior` means the take did not sound like any candidate, which is a better answer than
forcing a pick.

Use it for listening games ("did they say A or B?"), for checking a recogniser's best guess
against its runners-up, or for words whose tones change in context.

## Lexical variants

Some words have more than one accepted tone (星期 xīngqī or xīngqí). Put the alternatives in a
target's `lexical_variants` with weights that sum to less than 1; the main tone takes the
remainder. A variant is accepted as correct, not graded as an error.
