---
title: Draw a readout
description: The pitch track and target contours, ready to draw, from explain.
sidebar:
  order: 4
---

`explain` takes the same request as `assess` and returns what a readout needs, as
`tonalkit.explain.v1`:

- `pitch`: one point per `frame_ms` (10 ms): its time `t_ms`, its pitch `chao` on the Chao scale
  (1 to 5, in the speaker's register; `null` when unvoiced), and the voicing probability;
- per syllable: its `label`, `start_ms` and `end_ms`, the contour it was judged on (`measured`),
  the target contour in context (`target`), and `assess`'s `p_correct`, `heard`, `deltas` and
  status;
- `overall`, `intended_rank` and `register_update`, as in `assess`.

The [live demo](/demo) draws exactly this: the measured contour over the target band, per
syllable. Its source is in
[`site/src/readout`](https://github.com/djt358/tonalkit/tree/main/site/src/readout), MIT or
Apache-2.0, if you want a starting point.

`explain` is in Rust (`tonalkit::explain`) and WebAssembly today; Swift and Python get it next.
