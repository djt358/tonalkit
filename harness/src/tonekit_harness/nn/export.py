"""`tkh nn export --select SPEC --pack PACK --out DIR`: the neural model's training and evaluation
data, one row per measured syllable (R141).

Per clip, as `tkh eval` grades it (same analysis cache, same register source): the analysis, the
intended reading decoded for its syllable spans, `tonalkit_py.nn_inputs` on those spans (the
features inference computes), the tone the speaker produced as the label, and what the pack heard
on each syllable as an argmax (`--heard-threshold 0`, R136): the fitted templates' answer the
model must beat, on exactly the same syllables. A syllable whose span is empty has no input and
is counted, not exported. Each row records its span; `--spans-from` takes the spans from an
independent aligner's TextGrids instead of the decode (R152), leaving out and counting the clips
they cannot split, while the templates' answer still comes from the engine's own decode.

Synthetic clips are refused unless `--allow-synthetic` is given; with it they are exported with
their source and transform (the synthetic family), so training can leave them out or count them
apart (R139). The calib speakers' sources must be cleared for fitting, as for `tkh fit`.
Analysis releases the GIL, so `--jobs N` analyses clips on N threads; rows keep selection order,
so the export does not depend on N."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tonalkit_py

from .. import calibration, clearance
from ..segmentation import Segmentation, SegmentationError
from ..segmentation import load as load_segmentation
from ..contracts.registry import RegistryError
from ..data_option import add_data_option, root_from
from ..evaluate import (
    DEFAULT_CACHE_DIR,
    REGISTER_FROM,
    EvalError,
    Grader,
    _graded_pack,
    base_accent,
    clip_registers,
    grading_target,
    pack_inventory,
    tonalkit_py_fingerprint,
)
from ..manifest import Clip, ManifestError, to_candidate_json
from ..registry import RefusalError, SelectionError
from ..registry.selection import Selection
from ..registry.runs import selection_from
from ..registry.selectors import add_select_option
from . import aligned, dataset
from .features import FULL, SCALARS, SETS, FeatureSet, feature_set


class ExportRunError(ValueError):
    """An export that may not run."""


def refuse_synthetic(synthetic_clips: Sequence[str], *, allow: bool) -> None:
    if synthetic_clips and not allow:
        shown = ", ".join(synthetic_clips[:3]) + (" ..." if len(synthetic_clips) > 3 else "")
        raise ExportRunError(
            f"{len(synthetic_clips)} synthetic clip(s) in the selection ({shown}): pass --allow-synthetic to export "
            "them, flagged, for an opt-in training run (R139)"
        )


def _map(fn: Callable, items: Iterable, jobs: int) -> list:
    items = list(items)
    if jobs <= 1:
        return [fn(i) for i in items]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(fn, items))


@dataclass(frozen=True)
class AlignedSpans:
    """Spans from an independent aligner's TextGrids instead of the engine's decode (R152)."""

    textgrids: Path  # <dir>/<speaker>/<utterance>.TextGrid, as MFA writes the align-prep corpus
    part: str = "rime"

    @property
    def label(self) -> str:
        return f"textgrid:{self.part}"

    def textgrid(self, clip: Clip) -> Path:
        """`<dir>/<speaker>/<utterance>.TextGrid`, or `<dir>/<utterance>.TextGrid` if the aligner
        wrote its output flat."""
        speaker, utterance = clip.speaker.rsplit("/", 1)[-1], clip.id.rsplit("/", 1)[-1]
        nested = self.textgrids / speaker / f"{utterance}.TextGrid"
        flat = self.textgrids / f"{utterance}.TextGrid"
        return flat if not nested.exists() and flat.exists() else nested

    def spans(self, clip: Clip, analysis: dict) -> list[dict]:
        path = self.textgrid(clip)
        try:
            blob = path.read_bytes()
        except FileNotFoundError:
            raise aligned.AlignError("no textgrid", f"{clip.id}: no {path}") from None
        frames = len(analysis["sonority"])
        if len(clip.intended.labels) != len(clip.intended.tones):
            raise aligned.AlignError("transcript", f"{clip.id}: the manifest row has no pinyin for every syllable")
        return aligned.clip_spans(blob, clip.intended.labels, frames=frames, part=self.part)


def _clip_rows(
    clip: Clip, grader: Grader, register_json: str | None, tones: list[str], fs: FeatureSet,
    spans_from: AlignedSpans | None = None,
) -> tuple[list[dict], int, str | None]:  # fmt: skip
    """The rows of one clip, how many of its syllables had an empty span, and why the aligner's
    spans refused the clip (then no rows), if they did."""
    analysis = grader.analysis(clip, register_json)
    parsed = json.loads(analysis)
    if fs.spectral and not parsed.get("low_band"):
        raise EvalError(f"{clip.id}: the analysis has no low-band track (made by an older build?); export with --no-cache")
    result, _ = grader.assess(clip, analysis)
    try:
        if spans_from is None:
            decoded = json.loads(
                tonalkit_py.decode(
                    analysis, grader.pack_toml, grader.calib_json,
                    json.dumps(grading_target(grader.accent_of(clip))), f"[{to_candidate_json(clip.intended)}]",
                )  # fmt: skip
            )
            spans = [s["span"] for s in decoded["candidates"][0]["syllables"]]
        else:
            try:
                spans = spans_from.spans(clip, parsed)
            except aligned.AlignError as e:
                return [], 0, e.reason
        inputs = json.loads(tonalkit_py.nn_inputs(analysis, json.dumps(spans), fs.id))
    except ValueError as e:
        raise EvalError(f"{clip.id}: {e}") from e
    spoken = clip.produced_tones or clip.intended.tones
    if not len(spoken) == len(spans) == len(result.syllables):
        raise EvalError(f"{clip.id}: {len(spoken)} spoken tones, {len(spans)} spans, {len(result.syllables)} graded")
    rows, empty = [], 0
    for i, (x, tone, graded) in enumerate(zip(inputs, spoken, result.syllables, strict=True)):
        if x is None:
            empty += 1
            continue
        if tone not in tones:
            raise EvalError(f"{clip.id}: syllable {i} has tone {tone!r}, not one of the pack's {', '.join(tones)}")
        rows.append({
            "features": np.asarray(x["features"], np.float32).reshape(fs.channels, fs.frames),
            "scalars": np.asarray(x["scalars"], np.float32).reshape(SCALARS),
            "label": tones.index(tone),
            "template": dataset.NOT_HEARD if graded.heard is None else tones.index(graded.heard),
            "syllable": i,
            "span": (int(spans[i]["start_frame"]), int(spans[i]["end_frame"])),
        })  # fmt: skip
    return rows, empty, None


def export(
    selection: Selection,
    pack: Path,
    calib: Path | None,
    *,
    register_from: str = "speaker",
    allow_synthetic: bool = False,
    jobs: int = 1,
    cache_dir: Path | None = DEFAULT_CACHE_DIR,
    selection_text: str = "",
    register: dict | None = None,
    features: FeatureSet = FULL,
    spans_from: AlignedSpans | None = None,
    segmentation: Segmentation | None = None,
) -> dataset.SyllableSet:
    if segmentation is not None and spans_from is not None:
        raise ExportRunError("--segmentation tunes the engine's spans, --spans-from replaces them: give one")
    clips = selection.grading_clips()
    refuse_synthetic([c.id for c in clips if c.synthetic is not None], allow=allow_synthetic)
    calib_items = tuple(i for i in selection.items if i.speaker.split == "calib")
    if calib_items:  # what may train must be cleared for fitting, as for tkh fit
        Selection(selection.audio_root, calib_items).for_fitting(register)
    files = calibration.load(pack, calib)
    argmax_pack, _ = _graded_pack(files.pack_toml, 0.0)
    tones = pack_inventory(files.pack_toml)
    seg = segmentation or Segmentation()
    try:
        calib_json = seg.calib(files.calib_json)
    except SegmentationError as e:
        raise ExportRunError(str(e)) from None
    grader = Grader(
        pack_toml=argmax_pack, calib_json=calib_json, accent=base_accent(files.pack_toml),
        root=selection.audio_root, cache_dir=cache_dir, accents=selection.accents(None),
        segmentation=None if seg.is_default else seg,
    )  # fmt: skip
    if register_from == "speaker" and jobs > 1:  # warm the cache the leave-one-out registers read
        _map(lambda c: grader.analysis(c, None), clips, jobs)
    registers, _ = clip_registers(clips, grader, register_from)
    per_clip = _map(lambda c: _clip_rows(c, grader, registers[c.id], tones, features, spans_from), clips, jobs)
    split_of = {q: s.split for q, s in selection.speakers.items()}
    cols: dict[str, list] = {c: [] for c in dataset.COLUMNS}
    skipped = 0
    unaligned: Counter[str] = Counter()
    for clip, (rows, empty, refused) in zip(clips, per_clip, strict=True):
        skipped += empty
        if refused is not None:
            unaligned[refused] += 1
        for r in rows:
            for k in ("features", "scalars", "label", "template", "syllable", "span"):
                cols[k].append(r[k])
            cols["speaker"].append(clip.speaker)
            cols["split"].append(split_of[clip.speaker])
            cols["clip"].append(clip.id)
            cols["source"].append(clip.source)
            cols["synthetic"].append(clip.synthetic is not None)
            cols["transform"].append("" if clip.synthetic is None else str(clip.synthetic.get("family", "synthetic")))
    n = len(cols["label"])
    meta = dataset.ExportMeta(
        tones=tuple(tones), lect=str(tomllib.loads(files.pack_toml)["pack"]["lect"]), pack=str(pack),
        pack_sha256=files.pack_sha256, calib_sha256=files.calib_sha256, tonalkit_py=tonalkit_py_fingerprint(),
        register_from=register_from, selection=selection_text, clips=len(clips), skipped_empty=skipped,
        features=features.id, spans=seg.label() if spans_from is None else spans_from.label,
        unaligned={r: unaligned[r] for r in aligned.REASONS if unaligned[r]},
    )  # fmt: skip
    return dataset.SyllableSet(
        meta=meta,
        features=np.stack(cols["features"]) if n else np.zeros((0, features.channels, features.frames), np.float32),
        scalars=np.stack(cols["scalars"]) if n else np.zeros((0, SCALARS), np.float32),
        label=np.asarray(cols["label"], np.int16),
        template=np.asarray(cols["template"], np.int16),
        speaker=np.asarray(cols["speaker"], str),
        split=np.asarray(cols["split"], str),
        clip=np.asarray(cols["clip"], str),
        syllable=np.asarray(cols["syllable"], np.int16),
        source=np.asarray(cols["source"], str),
        synthetic=np.asarray(cols["synthetic"], bool),
        transform=np.asarray(cols["transform"], str),
        span=np.asarray(cols["span"], np.int32).reshape(n, 2),
    )


def _run(args: argparse.Namespace) -> int:
    try:
        register = clearance.read_register(args.register)
        selection = selection_from(args.select, root_from(args), args.pack, default_splits=None)
        text = " ".join(f"--select {s.text}" for s in args.select)
        s = export(
            selection, Path(args.pack), None if args.calib is None else Path(args.calib),
            register_from=args.register_from, allow_synthetic=args.allow_synthetic, jobs=args.jobs,
            cache_dir=None if args.no_cache else DEFAULT_CACHE_DIR, selection_text=text, register=register,
            features=feature_set(args.features),
            spans_from=None if args.spans_from is None else AlignedSpans(Path(args.spans_from), args.span_part),
            segmentation=None if args.segmentation is None else load_segmentation(args.segmentation),
        )  # fmt: skip
        dataset.save(s, Path(args.out))
    except (ExportRunError, SegmentationError, EvalError, SelectionError, RegistryError, RefusalError, ManifestError,
            dataset.ExportError, OSError) as e:  # fmt: skip
        print(f"error: {e}", file=sys.stderr)
        return 1
    m = dataset.mix(s)
    splits = ", ".join(f"{k} {int((s.split == k).sum())}" for k in dataset.SPLITS if (s.split == k).any())
    print(
        f"exported {m['rows']} syllables of {s.meta.clips} clips, {m['speakers']} speakers ({splits or 'none'}); "
        f"{s.meta.skipped_empty} with no span left out; features {s.meta.features}; spans {s.meta.spans}"
        + "".join(f"\n  clips the aligner's spans refused: {k} {v}" for k, v in s.meta.unaligned.items())
        + f"\n  {args.out}\n"
        f"  then: uv run tkh nn train {args.out} --out <model dir>"
    )
    return 0


def register(actions) -> None:
    p = actions.add_parser("export", help="per-syllable features, labels and the templates' answer, for tkh nn train (R141)")
    add_select_option(p, "every split")
    add_data_option(p)
    p.add_argument("--pack", required=True, help="the pack whose argmax answer the model must beat (the fitted pack)")
    p.add_argument("--calib", help="calibration JSON (default: <pack stem>.calib.json beside the pack if it exists)")
    p.add_argument("--out", required=True, help="export directory (replaced); keep it under the data root: it names clips")
    p.add_argument("--register-from", choices=REGISTER_FROM, default="speaker",
                   help="where a clip's register comes from, as for tkh eval (default speaker, as the native baseline)")  # fmt: skip
    p.add_argument("--allow-synthetic", action="store_true", help="export synthetic clips too, flagged (R139)")
    p.add_argument("--features", default=FULL.name, choices=[f.name for f in SETS.values()],
                   help="feature set (R150; default full: every other set is a slice of it, so one export trains every arm)")  # fmt: skip
    p.add_argument("--spans-from", metavar="DIR",
                   help="cut each syllable at an independent aligner's TextGrid (DIR/<speaker>/<utterance>.TextGrid) "
                        "instead of the engine's decode; clips it cannot split are left out and counted (R152)")  # fmt: skip
    p.add_argument("--span-part", choices=aligned.PARTS, default="rime",
                   help="with --spans-from: each span is the syllable's rime (default) or the whole syllable")
    p.add_argument("--segmentation", metavar="FILE",
                   help="engine spans under other segmentation settings (tkh nn segtune's output, R154); "
                        "recorded in the export's spans field")  # fmt: skip
    p.add_argument("--jobs", type=int, default=1, help="threads analysing clips (default 1)")
    p.add_argument("--no-cache", action="store_true", help="neither read nor write the analysis cache")
    p.add_argument("--register", help="data register (default: data-register.csv at the repository root)")
    p.set_defaults(func=_run)

