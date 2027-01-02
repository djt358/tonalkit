"""`tkh nn segtune`: tune the engine's segmentation toward an independent aligner's syllable
boundaries (R154). The span test (R152, R153) found the engine's spans cost the tone model about
17 points: this is step 1, the cheap fix, before a frame classifier.

For each clip it decodes the intended reading under candidate settings, exactly as `tkh nn export`
does, and compares each syllable's engine span with the aligner's (tone-flat grids, so the target
cannot encode the intended tone). Per aligned syllable:

- **same**: the engine span's centre lies inside the aligner's span for the same syllable;
- **wrong nucleus**: it lies inside another syllable's aligned span, the decoder put this syllable
  on a neighbour's vowel;
- **outside**: inside no aligned span (silence, an initial, a gap);
- **empty**: the decode left the syllable no span.

The objective is the mean overlap (intersection over union) of the two spans over every aligned
syllable, empty ones counting 0: it rewards assignment first and edges second. Coordinate search
from the engine's defaults, two passes over a fixed grid per knob, on the fit splits only (default
calib and dev). `--params FILE` scores given settings against the defaults once, with no search:
the way to look at heldout.

Writes `segmentation.json` (the best settings, `tkh eval --segmentation` and `tkh nn export
--segmentation` read it) and `segtune.md` under `--out`. Both name no clip, but keep them under the
data root with the export they came from."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import tonalkit_py

from .. import calibration, clearance
from .. import segmentation as seg
from ..contracts.registry import RegistryError
from ..data_option import add_data_option, root_from
from ..evaluate import DEFAULT_CACHE_DIR, EvalError, Grader, base_accent, clip_registers, grading_target
from ..manifest import Clip, ManifestError, to_candidate_json
from ..registry import RefusalError, SelectionError
from ..registry.runs import selection_from
from ..registry.selection import Selection
from ..registry.selectors import add_select_option
from . import aligned
from .export import AlignedSpans, _map
from .spans import LENGTH_EDGES, LENGTH_NAMES

FRAME_MS = 10.0
FIT_SPLITS = ("calib", "dev")
# The values each knob may take in the search. Each grid holds the engine's default.
GRID: dict[str, tuple[float, ...]] = {
    "dip_db": (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0),
    "min_nucleus_gap": (3, 4, 5, 6, 8, 10, 12),
    "default_rate_s": (0.14, 0.17, 0.2, 0.22, 0.25, 0.3),
    "dur_sigma": (0.2, 0.3, 0.4, 0.6, 0.8, 1.2),
    "filler_per_frame": (0.0, 0.01, 0.03, 0.06, 0.1),
    "insertion_llr": (-6.0, -4.0, -2.0, -1.0, -0.5),
}
PASSES = 2
OUTCOMES = ("same", "wrong nucleus", "outside", "empty")


class SegtuneError(ValueError):
    """A tuning run that may not go ahead."""


@dataclass(frozen=True)
class ClipCase:
    """One clip, analysed once: its analysis under the engine's defaults, and the aligner's spans."""

    clip: Clip
    analysis: str
    aligned: tuple[tuple[int, int], ...]


@dataclass
class Score:
    syllables: int = 0
    iou: float = 0.0  # summed; mean via .mean_iou
    outcomes: dict[str, int] = field(default_factory=lambda: dict.fromkeys(OUTCOMES, 0))
    onset: list[float] = field(default_factory=list)  # ms, signed (engine - aligned), "same" only
    offset: list[float] = field(default_factory=list)
    extra_nuclei: int = 0  # nuclei beyond one per syllable, summed over clips
    by_length: dict[str, tuple[int, float, int]] = field(default_factory=dict)  # name -> (n, iou sum, same)

    @property
    def mean_iou(self) -> float:
        return self.iou / self.syllables if self.syllables else 0.0

    def share(self, outcome: str) -> float:
        return self.outcomes[outcome] / self.syllables if self.syllables else 0.0

    def add(self, other: Score) -> None:
        self.syllables += other.syllables
        self.iou += other.iou
        for k in OUTCOMES:
            self.outcomes[k] += other.outcomes[k]
        self.onset += other.onset
        self.offset += other.offset
        self.extra_nuclei += other.extra_nuclei
        for k, (n, i, s) in other.by_length.items():
            n0, i0, s0 = self.by_length.get(k, (0, 0.0, 0))
            self.by_length[k] = (n0 + n, i0 + i, s0 + s)


def length_name(n: int) -> str:
    for edge, name in zip(LENGTH_EDGES, LENGTH_NAMES, strict=False):
        if n < edge:
            return name
    return LENGTH_NAMES[-1]


def iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0 and inter > 0 else 0.0


def score_clip(engine: Sequence[tuple[int, int]], target: Sequence[tuple[int, int]], nuclei: int) -> Score:
    """Compare one clip's engine spans with the aligner's, syllable by syllable."""
    if len(engine) != len(target):
        raise SegtuneError(f"{len(engine)} engine spans for {len(target)} aligned syllables")
    s = Score(syllables=len(target), extra_nuclei=max(0, nuclei - len(target)))
    name = length_name(len(target))
    same_here, iou_here = 0, 0.0
    for i, (e, a) in enumerate(zip(engine, target, strict=True)):
        if e[1] <= e[0]:
            s.outcomes["empty"] += 1
            continue
        centre = (e[0] + e[1]) / 2
        inside = [j for j, t in enumerate(target) if t[0] <= centre < t[1]]
        if i in inside:
            s.outcomes["same"] += 1
            same_here += 1
            s.onset.append((e[0] - a[0]) * FRAME_MS)
            s.offset.append((e[1] - a[1]) * FRAME_MS)
        elif inside:
            s.outcomes["wrong nucleus"] += 1
        else:
            s.outcomes["outside"] += 1
        iou_here += iou(e, a)
    s.iou = iou_here
    s.by_length[name] = (len(target), iou_here, same_here)
    return s


def engine_spans(case: ClipCase, grader: Grader, setting: seg.Segmentation, calib_json: str | None) -> tuple[list[tuple[int, int]], int]:
    """The clip's spans from the engine's decode of its intended reading under `setting`, and its
    nucleus count."""
    analysis = setting.analysis(case.analysis)
    decoded = json.loads(
        tonalkit_py.decode(
            analysis, grader.pack_toml, calib_json,
            json.dumps(grading_target(grader.accent_of(case.clip))), f"[{to_candidate_json(case.clip.intended)}]",
        )  # fmt: skip
    )
    spans = [(int(x["span"]["start_frame"]), int(x["span"]["end_frame"])) for x in decoded["candidates"][0]["syllables"]]
    return spans, len(json.loads(analysis)["nuclei"])


def evaluate(cases: Sequence[ClipCase], grader: Grader, setting: seg.Segmentation, base_calib: str | None, jobs: int = 1) -> Score:
    calib_json = setting.calib(base_calib)

    def one(case: ClipCase) -> Score:
        spans, nuclei = engine_spans(case, grader, setting, calib_json)
        return score_clip(spans, case.aligned, nuclei)

    total = Score()
    for s in _map(one, cases, jobs):
        total.add(s)
    return total


def with_knob(setting: seg.Segmentation, knob: str, value: float) -> seg.Segmentation:
    if knob == "dip_db":
        return replace(setting, dip_db=float(value))
    if knob == "min_nucleus_gap":
        return replace(setting, min_nucleus_gap=int(value))
    decode = {**setting.decode, knob: float(value)}
    return replace(setting, decode=decode)


def knob_value(setting: seg.Segmentation, knob: str, defaults: dict[str, float]) -> float:
    if knob == "dip_db":
        return setting.dip_db
    if knob == "min_nucleus_gap":
        return setting.min_nucleus_gap
    return setting.decode.get(knob, defaults[knob])


def canonical(setting: seg.Segmentation, defaults: dict[str, float]) -> seg.Segmentation:
    """The same settings with decode keys that equal the calibration's dropped."""
    return replace(setting, decode={k: v for k, v in setting.decode.items() if defaults.get(k) != v})


@dataclass
class Step:
    knob: str
    value: float
    mean_iou: float
    same: float
    kept: bool


def search(
    score: Callable[[seg.Segmentation], Score], defaults: dict[str, float], grid: dict[str, tuple[float, ...]] = GRID,
    passes: int = PASSES,
) -> tuple[seg.Segmentation, Score, list[Step]]:
    """Coordinate search from the defaults: for each knob in turn, every grid value with the others
    held, keeping the best mean overlap (ties keep the current value, so the result is the
    defaults unless something beats them). Deterministic: grid order, no randomness."""
    best = seg.Segmentation()
    best_score = score(best)
    key = lambda s: (s.dip_db, s.min_nucleus_gap, tuple(sorted(s.decode.items())))  # noqa: E731
    seen: dict[tuple, Score] = {key(canonical(best, defaults)): best_score}
    steps: list[Step] = []
    for _ in range(passes):
        moved = False
        for knob, values in grid.items():
            current = knob_value(best, knob, defaults)
            for v in values:
                if v == current:
                    continue
                cand = canonical(with_knob(best, knob, v), defaults)
                if key(cand) not in seen:
                    seen[key(cand)] = score(cand)
                s = seen[key(cand)]
                better = s.mean_iou > best_score.mean_iou + 1e-12
                steps.append(Step(knob, v, s.mean_iou, s.share("same"), better))
                if better:
                    best, best_score, moved = cand, s, True
                    current = v
        if not moved:
            break
    return best, best_score, steps


def sample(clips: Sequence[Clip], n: int | None, seed: int) -> list[Clip]:
    """Up to `n` clips, picked by a hash of the seed and the clip id (the same clips on every
    machine), in id order."""
    if n is None or n >= len(clips):
        return sorted(clips, key=lambda c: c.id)
    key = lambda c: hashlib.sha256(f"{seed}:{c.id}".encode()).hexdigest()  # noqa: E731
    return sorted(sorted(clips, key=key)[:n], key=lambda c: c.id)


def cases_for(clips: Sequence[Clip], grader: Grader, target: AlignedSpans, jobs: int) -> tuple[list[ClipCase], dict[str, int]]:
    """Analyse each clip once (the cache), with its speaker's leave-one-out register as the export
    does, and read the aligner's spans. Clips the aligner refused are counted, not used."""
    registers, _ = clip_registers(list(clips), grader, "speaker")

    def one(clip: Clip) -> ClipCase | str:
        analysis = grader.analysis(clip, registers[clip.id])
        try:
            spans = target.spans(clip, json.loads(analysis))
        except aligned.AlignError as e:
            return e.reason
        return ClipCase(clip, analysis, tuple((int(s["start_frame"]), int(s["end_frame"])) for s in spans))

    out, refused = [], {}
    for r in _map(one, clips, jobs):
        if isinstance(r, str):
            refused[r] = refused.get(r, 0) + 1
        else:
            out.append(r)
    return out, refused


# ---- report ------------------------------------------------------------------------------------


def _median(xs: list[float]) -> str:
    return f"{float(np.median(xs)):+.0f}" if xs else "n/a"


def _abs_median(xs: list[float]) -> str:
    return f"{float(np.median(np.abs(xs))):.0f}" if xs else "n/a"


def report(
    rows: Sequence[tuple[str, seg.Segmentation, Score]], *, splits: str, clips: int, refused: dict[str, int],
    steps: Sequence[Step] = (), target: str = "",
) -> str:
    """Markdown: each setting's assignment and edge errors, then by clip length, then the search."""
    lines = [
        "# Segmentation against the aligner (R154)",
        "",
        f"- splits: {splits}; clips scored: {clips}" + (f"; refused by the aligner's spans: " + ", ".join(f"{k} {v}" for k, v in sorted(refused.items())) if refused else ""),
        f"- target: {target}" if target else "- target: aligned spans",
        "- overlap = mean intersection over union per aligned syllable (empty = 0), the objective.",
        "- same / wrong nucleus / outside / empty: where the engine span's centre falls (see `tkh nn segtune --help`).",
        "- edges: median signed and median absolute error in ms, engine minus aligner, over 'same' syllables.",
        "",
        "| settings | syllables | overlap | same | wrong nucleus | outside | empty | onset ms (abs) | offset ms (abs) | extra nuclei per clip |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, setting, s in rows:
        lines.append(
            f"| {name}: {setting.label()} | {s.syllables} | {s.mean_iou:.3f} | "
            + " | ".join(f"{s.share(k):.3f}" for k in OUTCOMES)
            + f" | {_median(s.onset)} ({_abs_median(s.onset)}) | {_median(s.offset)} ({_abs_median(s.offset)}) | "
            f"{s.extra_nuclei / clips if clips else 0:.2f} |"
        )
    lines += ["", "## By clip length", "", "| settings | " + " | ".join(LENGTH_NAMES) + " |", "|---|" + "---:|" * len(LENGTH_NAMES)]
    for name, _, s in rows:
        cells = []
        for k in LENGTH_NAMES:
            n, i, same = s.by_length.get(k, (0, 0.0, 0))
            cells.append(f"{i / n:.3f} / {same / n:.3f} (n={n})" if n else "n/a")
        lines.append(f"| {name} (overlap / same) | " + " | ".join(cells) + " |")
    if steps:
        lines += ["", "## Search", "", "| knob | value | overlap | same | kept |", "|---|---:|---:|---:|---|"]
        lines += [f"| {t.knob} | {t.value:g} | {t.mean_iou:.4f} | {t.same:.3f} | {'yes' if t.kept else ''} |" for t in steps]
    return "\n".join(lines) + "\n"


# ---- cli ---------------------------------------------------------------------------------------


def _run(args: argparse.Namespace) -> int:
    try:
        register = clearance.read_register(args.register)
        selection = selection_from(args.select, root_from(args), args.pack, default_splits=None)
        splits = sorted({i.speaker.split for i in selection.items})
        if args.params is None and (bad := [s for s in splits if s not in FIT_SPLITS]):
            raise SegtuneError(f"the search fits on {' and '.join(FIT_SPLITS)} only, the selection has {', '.join(bad)}: "
                               "score heldout once with --params")  # fmt: skip
        calib_items = tuple(i for i in selection.items if i.speaker.split == "calib")
        if calib_items:
            Selection(selection.audio_root, calib_items).for_fitting(register)
        files = calibration.load(args.pack, args.calib)
        if files.calib_json is None:
            raise SegtuneError("the decode settings live in the calibration: give --calib")
        defaults = {k: float(v) for k, v in json.loads(files.calib_json)["decode"].items() if k in seg.DECODE_KEYS}
        grader = Grader(
            pack_toml=files.pack_toml, calib_json=files.calib_json, accent=base_accent(files.pack_toml),
            root=selection.audio_root, cache_dir=None if args.no_cache else DEFAULT_CACHE_DIR,
            accents=selection.accents(None),
        )  # fmt: skip
        if args.clips < 0:
            raise SegtuneError(f"--clips must be 0 (all) or more, got {args.clips}")
        clips = sample(selection.grading_clips(), args.clips or None, args.seed)
        target = AlignedSpans(Path(args.textgrids), args.span_part)
        cases, refused = cases_for(clips, grader, target, args.jobs)
        if not cases:
            raise SegtuneError("no clip had aligned spans: check --textgrids")
        score = lambda s: evaluate(cases, grader, s, files.calib_json, args.jobs)  # noqa: E731
        default = seg.Segmentation()
        if args.params is not None:
            given = seg.load(args.params)
            rows = [("default", default, score(default)), ("given", given, score(given))]
            steps: list[Step] = []
            best = given
        else:
            best, best_score, steps = search(score, defaults)
            rows = [("default", default, score(default)), ("tuned", best, best_score)]
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        text = report(rows, splits=", ".join(splits), clips=len(cases), refused=refused, steps=steps, target=target.label)
        (out / "segtune.md").write_text(text, encoding="utf-8")
        if args.params is None:
            seg.save(best, out / "segmentation.json")
    except (SegtuneError, seg.SegmentationError, EvalError, SelectionError, RegistryError, RefusalError,
            ManifestError, OSError) as e:  # fmt: skip
        print(f"error: {e}", file=sys.stderr)
        return 1
    (_, _, d), (_, _, t) = rows
    print(
        f"{len(cases)} clips ({', '.join(splits)}): overlap {d.mean_iou:.3f} -> {t.mean_iou:.3f}, "
        f"same syllable {d.share('same'):.3f} -> {t.share('same'):.3f}; {best.label()}\n  {out / 'segtune.md'}"
        + ("" if args.params else f"\n  {out / 'segmentation.json'}")
    )
    return 0


def register(actions) -> None:
    p = actions.add_parser("segtune", help="tune the engine's segmentation toward an aligner's boundaries (R154)",
                           description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    add_data_option(p)
    add_select_option(p, "every split (the search needs calib and dev only)")
    p.add_argument("--pack", required=True, help="the pack (the fitted one the export uses)")
    p.add_argument("--calib", help="calibration JSON (default: <pack stem>.calib.json beside the pack)")
    p.add_argument("--textgrids", required=True, metavar="DIR", help="the aligner's TextGrids (tone-flat, R153)")
    p.add_argument("--span-part", choices=aligned.PARTS, default="syllable",
                   help="the aligned part to match (default syllable: an engine span is a whole syllable, and the "
                        "span test scored rime and syllable the same, R153)")  # fmt: skip
    p.add_argument("--out", required=True, help="directory for segtune.md and segmentation.json")
    p.add_argument("--clips", type=int, default=2000, help="clips to score, a fixed hashed sample (default 2000; 0 = all)")
    p.add_argument("--seed", type=int, default=0, help="the sample's seed (default 0)")
    p.add_argument("--params", metavar="FILE", help="score these settings against the defaults, no search (for heldout)")
    p.add_argument("--jobs", type=int, default=1, help="threads (default 1)")
    p.add_argument("--no-cache", action="store_true", help="neither read nor write the analysis cache")
    p.add_argument("--register", help="data register (default: data-register.csv at the repository root)")
    p.set_defaults(func=_run)
