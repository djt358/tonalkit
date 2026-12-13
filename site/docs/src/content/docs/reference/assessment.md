---
title: Assessment result
description: Every field of tonalkit.assessment.v1.
sidebar:
  order: 1
---

What `assess` returns. Field names are the same in every binding (Swift uses camelCase).

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | `"tonalkit.assessment.v1"` |
| `intended` | string | The intended candidate's id |
| `intended_rank` | integer | 1 when the intended reading beat every distractor |
| `margin_llr` | number | Intended log-likelihood ratio minus the best competitor's (a distractor or the null) |
| `syllables` | array | One entry per intended syllable, below |
| `overall` | number or null | The utterance grade; `null` when no syllable was measured |
| `accent_fit` | array | Fit per accent in the request's `compare_accents`; empty otherwise |
| `register_update` | object | The speaker's register after this take: `floor_st`, `median_st`, `ceil_st`, `n_syllables` |

## Syllables

| Field | Type | Meaning |
|---|---|---|
| `expected` | string | The intended tone |
| `p_correct` | number | How likely the syllable was the intended tone, 0 to 1 |
| `distance` | number or null | Distance of the measured shape from the target shape |
| `heard` | string or null | The tone it clearly sounded like (over the pack's heard threshold), or `null` |
| `heard_as` | string or null | The text of a confusion hit from transcript evidence (a recogniser heard a different word), if any |
| `deltas` | array | Advice: `{ "kind": "StartHigher", "amount": 0.8 }`; see [Grade a word](/docs/guides/grade-a-word/#advice) |
| `component` | string or null | Which realisation of the tone it was judged against, such as `cmn-standard/t3-final-dip#0` |
| `measured` | object | `"Full"`, `{ "Partial": { "issues": [...] } }` or `{ "NotMeasured": { "issue": ... } }` |
| `basis` | array | The evidence that contributed: `Acoustic`, `Transcript`, `Neural` |

The other results are `tonalkit.lattice.v1` ([Tone lattice](/docs/guides/tone-lattice/)) and
`tonalkit.explain.v1` ([Draw a readout](/docs/guides/draw-a-readout/)). The Rust types in
[`tonalkit-core`](https://github.com/djt358/tonalkit/tree/main/crates/tonalkit-core/src) are the
source of truth.
