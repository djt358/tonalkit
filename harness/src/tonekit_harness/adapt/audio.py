"""A public corpus's audio as the corpus keeps it: 16 kHz mono PCM16 WAV (docs/s05/contracts.md
section 3), resampled from whatever rate and channels the download has (`ingest`).

A file whose RIFF header says it is longer than it is, but whose data chunk is all there, is read
(ruling R141): scipy warns "Reached EOF prematurely" for it just as for a data chunk cut short, and
the strict reading the kit's own recordings get would drop both. A data chunk cut short is dropped
however the RIFF size reads."""

from __future__ import annotations

import re
import struct
import warnings
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from ..ingest import pcm16_wav, read_16k_mono, strict_wav_warnings

_EOF_WARNING = "Reached EOF prematurely"
_UNREADABLE = (OSError, ValueError, struct.error, wavfile.WavFileWarning)


def data_chunk_whole(path: Path) -> bool:
    """The file's data chunk has every byte its header declares. Chunks are walked by the file's
    own length, not the RIFF size (the field that is wrong in the files R141 reads)."""
    blob = path.read_bytes()
    pos = 12
    while pos + 8 <= len(blob):
        chunk_id, size = blob[pos : pos + 4], struct.unpack("<I", blob[pos + 4 : pos + 8])[0]
        if chunk_id == b"data":
            return pos + 8 + size <= len(blob)
        pos += 8 + size + (size & 1)
    return False


def _read(path: Path) -> np.ndarray:
    """16 kHz mono float samples; raises one of `_UNREADABLE` saying why not. A data chunk shorter
    than its header declares is refused whatever the RIFF size says: with an honest RIFF size scipy
    returns the short data without a warning."""
    cut = ValueError("data chunk cut short (the file ends before the size its header declares)")
    try:
        with strict_wav_warnings():
            samples = read_16k_mono(path)
    except wavfile.WavFileWarning as e:
        if _EOF_WARNING not in str(e):
            raise
        if not data_chunk_whole(path):
            raise cut from e
        with strict_wav_warnings():
            warnings.filterwarnings("ignore", message=_EOF_WARNING, category=wavfile.WavFileWarning)
            return read_16k_mono(path)
    if not data_chunk_whole(path):
        raise cut
    return samples


def unreadable_reason(path: Path) -> str | None:
    """Why the file at `path` cannot be converted, with numbers left out so that files failing the
    same way give the same text; None if it can be."""
    try:
        samples = _read(path)
    except _UNREADABLE as e:
        return re.sub(r"\d+", "N", f"{type(e).__name__}: {e}")
    return None if samples.size else "no samples"


def converted(path: Path) -> bytes | None:
    """The WAV file at `path` as 16 kHz mono PCM16 WAV bytes; None if it cannot be read or holds
    no samples (the utterance is then dropped, and counted)."""
    try:
        samples = _read(path)
    except _UNREADABLE:
        return None
    return pcm16_wav(samples) if samples.size else None
