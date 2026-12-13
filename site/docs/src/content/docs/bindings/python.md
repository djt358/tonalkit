---
title: Python
description: tonalkit_py, JSON in and JSON out, the same numbers as Rust.
sidebar:
  order: 3
---

`crates/tonalkit-py` builds the `tonalkit_py` module with PyO3 and maturin. Every function takes and
returns JSON text in the same format as Rust's serde types, so results match the CLI exactly.
Python 3.11+.

## Install

Not on PyPI yet. From a clone, with a Rust toolchain installed:

```sh
pip install ./crates/tonalkit-py
```

## Use

```python
import tonalkit_py

analysis = tonalkit_py.analyze(pcm, 16_000)                                   # Analysis JSON
graded = tonalkit_py.assess(analysis, pack_toml, calib_json, request_json)    # tonalkit.assessment.v1
```

`pcm` is 16 kHz mono floats in -1..1: a list, or a one-dimensional float32 or float64 buffer such
as a NumPy array. `calib_json` may be `None` for the pack's own seed values.

The module also has `decode`, `lattice`, `roll_register` and `roll_register_lite`; their
signatures and docs are in
[`tonalkit_py.pyi`](https://github.com/djt358/tonalkit/blob/main/crates/tonalkit-py/tonalkit_py.pyi).
Failures raise `ValueError` with the library's message (`TypeError` for audio that isn't audio).
