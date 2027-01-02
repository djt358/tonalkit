"""Segmentation settings other than the engine's defaults (R154): the nucleus detector's dip and
gap, applied to a cached analysis with `tonalkit_py.resegment`, and the decoder's duration prior
and path costs, applied to the calibration's `decode` section. `tkh nn segtune` writes one,
`tkh eval --segmentation` and `tkh nn export --segmentation` read it, so a tuned setting is
checked on the volunteer gate and trained on exactly as it was tuned.

The file (`tonalkit.segmentation.v1`):

    {"schema": "tonalkit.segmentation.v1", "dip_db": 2.0, "min_nucleus_gap": 6,
     "decode": {"default_rate_s": 0.22, "dur_sigma": 0.4}}

`decode` holds only the keys it changes; the rest of the calibration stays as it is."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import tonalkit_py

SCHEMA = "tonalkit.segmentation.v1"
DEFAULT_DIP_DB = 2.0  # tonalkit_segment::SegmentParams::default()
DEFAULT_GAP = 6
# The calibration's decode keys a segmentation may set, each with the range it accepts.
DECODE_KEYS: dict[str, tuple[float, float]] = {
    "filler_per_frame": (0.0, 1.0),
    "insertion_llr": (-20.0, 0.0),
    "dur_sigma": (0.05, 5.0),
    "default_rate_s": (0.05, 1.0),
    "unvoiced_syllable_llr": (-20.0, 0.0),
}


class SegmentationError(ValueError):
    """A segmentation file or setting that may not be used."""


@dataclass(frozen=True)
class Segmentation:
    dip_db: float = DEFAULT_DIP_DB
    min_nucleus_gap: int = DEFAULT_GAP
    decode: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not (math.isfinite(self.dip_db) and 0.0 <= self.dip_db <= 40.0):
            raise SegmentationError(f"dip_db must be between 0 and 40, got {self.dip_db}")
        if not (isinstance(self.min_nucleus_gap, int) and 1 <= self.min_nucleus_gap <= 100):
            raise SegmentationError(f"min_nucleus_gap must be a whole number of frames, 1 to 100, got {self.min_nucleus_gap}")
        for k, v in self.decode.items():
            if k not in DECODE_KEYS:
                raise SegmentationError(f"unknown decode key {k!r} (known: {', '.join(DECODE_KEYS)})")
            lo, hi = DECODE_KEYS[k]
            if not (isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi):
                raise SegmentationError(f"decode.{k} must be between {lo:g} and {hi:g}, got {v}")

    @property
    def resegments(self) -> bool:
        return (self.dip_db, self.min_nucleus_gap) != (DEFAULT_DIP_DB, DEFAULT_GAP)

    @property
    def is_default(self) -> bool:
        return not self.resegments and not self.decode

    def label(self) -> str:
        """A short name for reports and an export's `spans` field."""
        if self.is_default:
            return "engine"
        parts = [f"dip {self.dip_db:g}", f"gap {self.min_nucleus_gap}"] + [f"{k} {v:g}" for k, v in sorted(self.decode.items())]
        return "engine:" + ", ".join(parts)

    def analysis(self, analysis_json: str) -> str:
        """The analysis with its nuclei found again under these settings (unchanged if default)."""
        if not self.resegments:
            return analysis_json
        return tonalkit_py.resegment(analysis_json, float(self.dip_db), int(self.min_nucleus_gap))

    def calib(self, calib_json: str | None) -> str | None:
        """The calibration with these decode settings. Raises if there is none to change."""
        if not self.decode:
            return calib_json
        if calib_json is None:
            raise SegmentationError("decode settings need a calibration file to change: pass --calib")
        doc = json.loads(calib_json)
        if "decode" not in doc:
            raise SegmentationError("the calibration has no decode section")
        doc["decode"] = {**doc["decode"], **{k: float(v) for k, v in self.decode.items()}}
        return json.dumps(doc)

    def document(self) -> dict:
        return {"schema": SCHEMA, "dip_db": self.dip_db, "min_nucleus_gap": self.min_nucleus_gap,
                "decode": dict(sorted(self.decode.items()))}  # fmt: skip


def load(path: str | Path) -> Segmentation:
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SegmentationError(f"{path}: cannot read it: {e}") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise SegmentationError(f"{path}: not a {SCHEMA} file")
    extra = set(doc) - {"schema", "dip_db", "min_nucleus_gap", "decode"}
    if extra:
        raise SegmentationError(f"{path}: unknown key(s) {', '.join(sorted(extra))}")
    gap = doc.get("min_nucleus_gap", DEFAULT_GAP)
    if isinstance(gap, float) and gap.is_integer():
        gap = int(gap)
    try:
        return Segmentation(float(doc.get("dip_db", DEFAULT_DIP_DB)), gap, dict(doc.get("decode", {})))
    except SegmentationError as e:
        raise SegmentationError(f"{path}: {e}") from None


def save(s: Segmentation, path: str | Path) -> None:
    Path(path).write_text(json.dumps(s.document(), indent=1) + "\n", encoding="utf-8")
