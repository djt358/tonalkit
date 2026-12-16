"""Writing and reading safetensors files (F32 only), for `tonalkit_nn::ToneNet` to load (R139,
R141). The format: an 8-byte little-endian header length, a JSON header (each tensor's dtype,
shape and byte offsets, and `__metadata__` strings), then the raw little-endian data. The bytes
depend only on the tensors and metadata: names are written sorted, and the header is padded to
8 bytes with spaces."""

from __future__ import annotations

import json
import struct
from collections.abc import Mapping

import numpy as np


def encode(tensors: Mapping[str, np.ndarray], metadata: Mapping[str, str]) -> bytes:
    """The safetensors bytes of `tensors` (written as F32) with `metadata`. Raises `ValueError`
    for a value that is not a finite number, naming its tensor."""
    header: dict = {"__metadata__": dict(sorted(metadata.items()))}
    blobs, offset = [], 0
    for name in sorted(tensors):
        array = np.asarray(tensors[name], dtype=np.float32)
        if not np.isfinite(array).all():
            raise ValueError(f"tensor {name!r} holds a value that is not a finite number")
        blob = np.ascontiguousarray(array, dtype="<f4").tobytes()
        header[name] = {"dtype": "F32", "shape": list(array.shape), "data_offsets": [offset, offset + len(blob)]}
        blobs.append(blob)
        offset += len(blob)
    text = json.dumps(header, separators=(",", ":"), sort_keys=False).encode("utf-8")
    text += b" " * (-len(text) % 8)
    return struct.pack("<Q", len(text)) + text + b"".join(blobs)


def decode(blob: bytes) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """The tensors and metadata of an F32 safetensors file. Raises `ValueError` if it is not one."""
    if len(blob) < 8:
        raise ValueError("not a safetensors file: shorter than its header length")
    (n,) = struct.unpack("<Q", blob[:8])
    if 8 + n > len(blob):
        raise ValueError("not a safetensors file: the header runs past the end")
    try:
        header = json.loads(blob[8 : 8 + n])
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"not a safetensors file: {e}") from e
    metadata = header.pop("__metadata__", {}) or {}
    data = blob[8 + n :]
    tensors = {}
    for name, info in header.items():
        if info.get("dtype") != "F32":
            raise ValueError(f"tensor {name!r} is {info.get('dtype')}, only F32 is read")
        start, end = info["data_offsets"]
        tensors[name] = np.frombuffer(data[start:end], dtype="<f4").reshape(info["shape"]).astype(np.float32)
    return tensors, metadata
