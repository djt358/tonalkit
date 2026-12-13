---
title: JavaScript (WebAssembly)
description: The engine in the browser or Node, compiled to WebAssembly.
sidebar:
  order: 4
---

`crates/tonalkit-wasm` compiles the engine to WebAssembly with wasm-bindgen. It runs on the
device: audio never leaves the browser. The functions mirror Python's (`analyze`, `decode`,
`lattice`, `assess`) plus `explain`, JSON text in and out; failures throw an `Error` with the
library's message.

## Build

Not on npm yet. From a clone:

```sh
rustup target add wasm32-unknown-unknown
scripts/build-wasm.sh out --target web      # or --target nodejs
```

`scripts/build-wasm.sh --check` names the wasm-bindgen-cli version it needs. The output is
`tonalkit_wasm.js` and `tonalkit_wasm_bg.wasm`; with binaryen installed it is also run through
`wasm-opt -Oz`.

## Use

```js
import init, { analyze, explain } from "./tonalkit_wasm.js";
await init();

const analysis = analyze(pcm, 16000); // Float32Array, 16 kHz mono
const shown = JSON.parse(explain(analysis, packToml, calibJson, request));
```

Analysis took about 300 ms for a 1.3-second word in Node on a cloud VM. Run it in a Web Worker so the page
stays responsive, as the [live demo](/demo) does
([`site/src/engine`](https://github.com/djt358/tonalkit/tree/main/site/src/engine)).
Browsers record at 44.1 or 48 kHz: resample to 16 kHz first.
