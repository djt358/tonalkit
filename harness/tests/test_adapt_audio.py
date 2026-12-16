"""Ruling R141: a public corpus's WAV whose RIFF header overstates the file's size, but whose data
chunk is all there, is read; one whose data chunk is cut short is still dropped. scipy warns
"Reached EOF prematurely" for both, and `strict_wav_warnings` (right for the kit's own recordings)
refused both, which dropped most of AISHELL-3 on DJ's Mac (59,450 of 88,035, 16 Dec)."""

from __future__ import annotations

import io
import struct
from pathlib import Path

import numpy as np
import pytest
from scipy.io import wavfile

from tonekit_harness.adapt.audio import converted, unreadable_reason
from tonekit_harness.ingest import TARGET_SR

RATE = 44_100


def clean_wav(seconds: float = 0.5, rate: int = RATE, extra: bytes = b"") -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    x = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16)
    buf = io.BytesIO()
    wavfile.write(buf, rate, x)
    return buf.getvalue() + extra


def with_riff_size(wav: bytes, size: int) -> bytes:
    return wav[:4] + struct.pack("<I", size) + wav[8:]


def data_offset(wav: bytes) -> int:
    """Where the data chunk's size field is (scipy writes a 44-byte header: 'data' at 36)."""
    i = wav.index(b"data")
    return i + 4


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def samples(wav_bytes: bytes) -> np.ndarray:
    return wavfile.read(io.BytesIO(wav_bytes))[1]


def test_a_clean_wav_converts(tmp_path):
    out = converted(write(tmp_path, "a.wav", clean_wav()))
    assert out is not None and wavfile.read(io.BytesIO(out))[0] == TARGET_SR


@pytest.mark.parametrize("delta", [2, 8, 1000, 1 << 20])
def test_a_riff_size_larger_than_the_file_is_read_when_the_data_chunk_is_whole(tmp_path, delta):
    wav = clean_wav()
    lied = with_riff_size(wav, len(wav) - 8 + delta)
    out = converted(write(tmp_path, "a.wav", lied))
    assert out is not None
    assert np.array_equal(samples(out), samples(converted(write(tmp_path, "b.wav", wav))))


def test_a_placeholder_riff_size_is_read_when_the_data_chunk_is_whole(tmp_path):
    out = converted(write(tmp_path, "a.wav", with_riff_size(clean_wav(), 0xFFFFFFFF)))
    assert out is not None


def test_a_data_chunk_cut_short_is_still_dropped(tmp_path):
    wav = clean_wav()
    cut = wav[: len(wav) - 400]  # the header still declares the whole data chunk
    assert converted(write(tmp_path, "a.wav", cut)) is None
    assert "cut short" in unreadable_reason(tmp_path / "a.wav")


def test_a_data_chunk_cut_short_with_an_honest_riff_size_is_still_dropped(tmp_path):
    wav = clean_wav()
    cut = wav[: len(wav) - 400]
    cut = with_riff_size(cut, len(cut) - 8)
    assert converted(write(tmp_path, "a.wav", cut)) is None


def test_a_file_that_is_not_a_wav_is_dropped_with_its_reason(tmp_path):
    p = write(tmp_path, "a.wav", b"RIFF\x00\x00not a wav")
    assert converted(p) is None
    assert unreadable_reason(p)  # some text saying why


def test_a_readable_file_has_no_reason(tmp_path):
    assert unreadable_reason(write(tmp_path, "a.wav", clean_wav())) is None


def test_the_reason_is_the_same_text_for_files_that_fail_the_same_way(tmp_path):
    """Numbers (offsets, sizes) are left out so the tally can group the reasons."""
    a = write(tmp_path, "a.wav", clean_wav(0.5)[:-400])
    b = write(tmp_path, "b.wav", clean_wav(0.9)[:-1000])
    assert unreadable_reason(a) == unreadable_reason(b)


def test_an_empty_data_chunk_is_dropped(tmp_path):
    header = clean_wav()[:44]
    empty = header[:40] + struct.pack("<I", 0)
    empty = with_riff_size(empty, len(empty) - 8)
    assert converted(write(tmp_path, "a.wav", empty)) is None


def test_a_trailing_chunk_after_a_whole_data_chunk_is_fine(tmp_path):
    wav = clean_wav()
    tail = b"LIST" + struct.pack("<I", 4) + b"INFO"
    full = with_riff_size(wav + tail, len(wav) + len(tail) - 8)
    assert converted(write(tmp_path, "a.wav", full)) is not None


# ---- the tally says why audio was not readable --------------------------------------------------


def test_adapt_tallies_why_audio_was_not_readable(tmp_path, capsys):
    from adapt_support import aishell3_download
    from intake_support import tkh

    from tonekit_harness.adapt import drops

    src = aishell3_download(tmp_path / "dl")
    code, out, err = tkh(capsys, "adapt", "aishell3", str(src), "--data", str(tmp_path / "data"))
    assert code == 0, err
    lines = out.splitlines()
    i = next(n for n, line in enumerate(lines) if drops.BAD_AUDIO in line)
    assert lines[i + 1].strip().startswith("1 × ValueError:")  # SSB00120003: not a WAV


def test_drops_keep_a_count_per_detail_most_common_first():
    from tonekit_harness.adapt.drops import BAD_AUDIO, Drops

    d = Drops()
    for uid, why in [("a", "x"), ("b", "y"), ("c", "y")]:
        d.add(BAD_AUDIO, uid, detail=why)
    d.add(BAD_AUDIO, "e")  # no detail
    assert d.counts[BAD_AUDIO] == 4
    assert d.details[BAD_AUDIO].most_common() == [("y", 2), ("x", 1)]
