"""The syllable export (`tonalkit.nn-export.v1`, R141): one row per measured syllable, with its
features, its label, what the fitted templates heard, and where it came from.

On disk it is a directory: `export.json` (the schema, the feature set, the tones, which pack
and build made it) and one `.npy` file per column, read without pickle (strings are fixed-width
unicode) and memory-mapped, so a training run need not hold every feature in memory twice. The
directory names clips and speakers, so it lives under the data root like the reports."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from .features import FEATURES, SCALARS, SETS, TARGET, FeatureSet, narrow

SCHEMA = "tonalkit.nn-export.v1"
META = "export.json"
SPLITS = ("calib", "dev", "heldout", "gate")
NOT_HEARD = -1
NO_SPAN = -1  # a span an export written before R152 did not record
COLUMNS = (
    "features",  # n × channels × frames float32 in meta.features (tonalkit_py.nn_inputs)
    "scalars",  # n × SCALARS float32
    "label",  # int16: index into meta.tones of the tone the speaker produced
    "template",  # int16: what the templates heard (argmax), or NOT_HEARD
    "speaker",  # qualified speaker id (corpus/speaker)
    "split",  # the speaker's corpus split
    "clip",  # qualified clip id
    "syllable",  # int16: the syllable's index in its clip
    "source",  # the clip's data-register source id
    "synthetic",  # bool
    "transform",  # the synthetic family that made it; "" for a real recording
    "span",  # n × 2 int32: the syllable's [start, end) frames the input was cut from (R152), or NO_SPAN
)
_STRINGS = ("speaker", "split", "clip", "source", "transform")


class ExportError(ValueError):
    """An export that is missing, foreign or inconsistent."""


@dataclass(frozen=True)
class ExportMeta:
    tones: tuple[str, ...]
    lect: str
    pack: str
    pack_sha256: str
    calib_sha256: str | None
    tonalkit_py: str
    register_from: str
    selection: str
    clips: int
    skipped_empty: int  # syllables whose span was empty: no input, so in neither model's count
    features: str = FEATURES  # the feature set's id (R150)
    spans: str = "engine"  # where the spans came from: the engine's decode, or "textgrid:<part>" (R152)
    unaligned: dict[str, int] = field(default_factory=dict)  # clips the aligner's spans refused, by reason

    @property
    def feature_set(self) -> FeatureSet:
        return SETS[self.features]

    def document(self, rows: int) -> dict:
        d = asdict(self)
        d["tones"] = list(self.tones)
        fs = self.feature_set
        return {"schema": SCHEMA, **d, "channels": fs.channels, "frames": fs.frames, "scalars": SCALARS,
                "rows": rows}  # fmt: skip


@dataclass(frozen=True)
class SyllableSet:
    meta: ExportMeta
    features: np.ndarray
    scalars: np.ndarray
    label: np.ndarray
    template: np.ndarray
    speaker: np.ndarray
    split: np.ndarray
    clip: np.ndarray
    syllable: np.ndarray
    source: np.ndarray
    synthetic: np.ndarray
    transform: np.ndarray
    span: np.ndarray | None = None  # None: not recorded (NO_SPAN on every row)

    def __post_init__(self) -> None:
        if self.span is None:
            object.__setattr__(self, "span", np.full((len(self.label), 2), NO_SPAN, np.int32))
        _check(self)

    def __len__(self) -> int:
        return len(self.label)

    def select(self, keep: np.ndarray) -> SyllableSet:
        """The rows where `keep` is true (a boolean mask) or the rows `keep` indexes, in its order."""
        return SyllableSet(self.meta, **{c: getattr(self, c)[keep] for c in COLUMNS})

    def narrow(self, want: FeatureSet) -> SyllableSet:
        """The same rows with `want`'s input, a slice of this set's (R150). Raises `ExportError` if
        this export's feature set does not contain it."""
        have = self.meta.feature_set
        if want == have:
            return self
        try:
            x = narrow(self.features, have, want)
        except ValueError as e:
            raise ExportError(f"this export's {e}; export again with a wider --features") from None
        cols = {c: getattr(self, c) for c in COLUMNS}
        cols["features"] = x
        return SyllableSet(replace(self.meta, features=want.id), **cols)


def _check(s: SyllableSet) -> None:
    n = len(s.label)
    for c in COLUMNS:
        if len(getattr(s, c)) != n:
            raise ExportError(f"column {c!r} has {len(getattr(s, c))} rows, label has {n}")
    if s.meta.features not in SETS:
        raise ExportError(f"unknown feature set {s.meta.features!r}")
    if s.span.ndim != 2 or s.span.shape[1] != 2:
        raise ExportError(f"span is {s.span.shape}, not n × 2")
    unknown = (s.span == NO_SPAN).all(axis=1)
    known = s.span[~unknown]
    if (known < 0).any() or (known[:, 1] < known[:, 0]).any():
        raise ExportError("a span starts before frame 0 or ends before it starts")
    fs = s.meta.feature_set
    if s.features.shape[1:] != (fs.channels, fs.frames) or s.scalars.shape[1:] != (SCALARS,):
        raise ExportError(f"features are {s.features.shape[1:]}, scalars {s.scalars.shape[1:]}: not {fs.id}")
    if n == 0:
        return
    tones = len(s.meta.tones)
    if s.label.min() < 0 or s.label.max() >= tones:
        raise ExportError(f"a label is outside the {tones} tones")
    if s.template.min() < NOT_HEARD or s.template.max() >= tones:
        raise ExportError(f"a template tone is outside the {tones} tones")
    bad = sorted(set(np.unique(s.split)) - set(SPLITS))
    if bad:
        raise ExportError(f"unknown split(s) {', '.join(bad)} (known: {', '.join(SPLITS)})")
    if ((s.transform != "") != s.synthetic.astype(bool)).any():
        raise ExportError("every synthetic row needs its transform, and a real row has none")
    if not np.array_equal(s.features[:, TARGET, :], np.broadcast_to(fs.target_mask, (n, fs.frames))):
        raise ExportError(f"a row's target channel is not {fs.id}'s fixed mask")
    if not (np.isfinite(s.features).all() and np.isfinite(s.scalars).all()):
        raise ExportError("a feature or scalar is not a finite number")


def save(s: SyllableSet, where: Path) -> None:
    """Write `s` to the directory `where`, replacing anything there, all at once (a sibling
    temporary directory renamed into place)."""
    where = Path(where)
    tmp = where.with_name(where.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for c in COLUMNS:
        value = getattr(s, c)
        if c in _STRINGS:
            value = value.astype(str)
        np.save(tmp / f"{c}.npy", value, allow_pickle=False)
    (tmp / META).write_text(json.dumps(s.meta.document(len(s)), indent=1) + "\n", encoding="utf-8")
    old = where.with_name(where.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if where.exists():
        where.rename(old)
    tmp.rename(where)
    shutil.rmtree(old, ignore_errors=True)


def load(where: Path, *, mmap: bool = False) -> SyllableSet:
    """Read an export. Raises `ExportError` if there is none, it is another schema or feature set,
    a column would need pickle, or the columns disagree."""
    where = Path(where)
    try:
        doc = json.loads((where / META).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ExportError(f"{where}: no export here (no {META})") from None
    except (OSError, json.JSONDecodeError) as e:
        raise ExportError(f"{where}: cannot read {META}: {e}") from e
    if doc.get("schema") != SCHEMA:
        raise ExportError(f"{where}: schema {doc.get('schema')!r} is not {SCHEMA}")
    if doc.get("features") not in SETS:
        known = ", ".join(SETS)
        raise ExportError(f"{where}: feature set {doc.get('features')!r} is not one this harness reads ({known}); export again")
    fields = {k: doc[k] for k in ExportMeta.__dataclass_fields__ if k in doc}
    fields["tones"] = tuple(fields["tones"])
    cols = {}
    for c in COLUMNS:
        if c == "span" and not (where / "span.npy").exists():
            continue  # written before R152: unknown spans
        try:
            cols[c] = np.load(where / f"{c}.npy", allow_pickle=False, mmap_mode="r" if mmap else None)
        except (OSError, ValueError) as e:
            raise ExportError(f"{where}: cannot read column {c!r}: {e}") from e
    try:
        meta = ExportMeta(**fields)
    except TypeError as e:
        raise ExportError(f"{where}: {META} lacks a field: {e}") from None
    return SyllableSet(meta, **cols)


def mix(s: SyllableSet) -> dict:
    """What a set is made of: rows real and synthetic, by source, transform and label, its
    speakers and clips, and a hash naming exactly which rows (clip, syllable, label, source,
    transform) are in it, so two runs can be shown to have read the same data."""
    h = hashlib.sha256()
    for row in zip(s.clip, s.syllable, s.label, s.source, s.transform, strict=True):
        h.update(("\t".join(str(v) for v in row) + "\n").encode("utf-8"))
    synthetic = int(np.count_nonzero(s.synthetic))
    labels = Counter(s.meta.tones[i] for i in s.label.tolist())
    return {
        "rows": len(s),
        "real_rows": len(s) - synthetic,
        "synthetic_rows": synthetic,
        "by_source": dict(sorted(Counter(s.source.tolist()).items())),
        "by_transform": dict(sorted(Counter(t for t in s.transform.tolist() if t).items())),
        "by_label": {t: labels[t] for t in s.meta.tones if labels[t]},
        "speakers": len(set(s.speaker.tolist())),
        "clips": len(set(s.clip.tolist())),
        "rows_sha256": h.hexdigest(),
    }
