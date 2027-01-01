"""Grade every manifest clip with tonalkit and collect one `Result` per clip.

Per clip: read the 16 kHz mono WAV, `tonalkit_py.analyze` it (cached on disk), then
`tonalkit_py.assess` the clip's intended reading against its distractors. The f0 is tonalkit's own
pYIN unless a named provider (`f0=`, see `pitch_tracks`) supplies the track. A speaker's `register`
clips are graded first, chained so each is analysed with the register learnt from the ones before
it, and the final register is given to that speaker's other clips; a speaker with no register
clips is analysed cold, clip by clip.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import struct
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from importlib import metadata
from pathlib import Path

import numpy as np
import tonalkit_py
from scipy.io import wavfile

from . import (
    calibration,
    clearance,
    eval_results,
    metrics,
    pitch_tracks,
    provenance,
    report,
    rolling_register,
    segmentation,
    speaker_register,
)
from .atomic import write_text_atomic
from .contracts.pack import PackError
from .contracts.registry import RegistryError
from .data_option import add_data_option
from .eval_input import NoClipsError, eval_input
from .ingest import TARGET_SR, strict_wav_warnings, to_float32
from .manifest import Clip, ManifestError, to_candidate_json
from .register_json import register_json as canonical_register
from .registry import SelectionError
from .registry.selectors import add_select_option
from .session_order import SessionOrderError

# harness/.cache/analysis, next to src/ (the directory is gitignored)
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache" / "analysis"

_REGISTER_SOURCES = {"ColdStart": "cold", "Given": "given"}


class EvalError(ValueError):
    """A clip could not be graded; the message names the clip."""


# A shape delta as (kind, amount): kind is a tonalkit `DeltaKind` name such as "WiderRange";
# amount is in Chao units, or in ms for "TurnEarlier" and "TurnLater".
Delta = tuple[str, float]


@dataclass
class Syllable:
    """One syllable of the intended reading, from tonalkit's `SyllableAssessment`."""

    expected: str
    heard: str | None
    p_correct: float
    distance: float | None
    measured: str  # "Full", "Partial" or "NotMeasured"
    deltas: list[Delta] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)  # tonalkit `MeasureIssue` names, e.g. "TooShort"

    @property
    def fallback(self) -> bool:
        """No syllable of the utterance could hold it (ruling R102: no nucleus and no unpitched
        candidate; tonalkit says `NoNucleus`, before R102 `Partial [Unvoiced]` with no distance):
        its p_correct is the calibration's fixed prior (`unvoiced_syllable_llr`, 0.047 as
        shipped), not a measurement of its tone."""
        legacy = self.measured == "Partial" and self.distance is None and "Unvoiced" in self.issues
        return "NoNucleus" in self.issues or legacy

    @property
    def unpitched(self) -> bool:
        """Speech with a vowel's spectrum but no pitch (a creaky vowel), scored on the
        calibration's unpitched evidence (ruling R103) rather than on a contour: `Partial`, or
        `NotMeasured` (the clip unscored) when the calibration has no such evidence."""
        return "Unpitched" in self.issues


@dataclass
class Result:
    """How tonalkit graded one clip."""

    id: str
    set: str
    pair: str | None
    label: str
    speaker: str
    overall: float | None  # None: no syllable was measured ("tone not checked")
    intended_rank: int  # 1: the intended reading beat every distractor
    margin_llr: float
    syllables: list[Syllable]
    register_source: str  # "cold" (estimated from this clip alone) or "given" (from register clips)
    issues: list[str] = field(default_factory=list)  # the analysis's signal issues, e.g. "LowSnr"

    @property
    def missing(self) -> bool:
        """A syllable of the card had no nucleus, pitched or unpitched (ruling R102): since ruling
        R104 tonalkit leaves such a clip unscored (`overall` None), a reject at every threshold."""
        return any(s.fallback for s in self.syllables)

    @property
    def decided_by_fallback(self) -> bool:
        """The overall (the lowest syllable) is a fallback syllable's fixed prior: the clip's accept
        or reject says nothing about its tones."""
        return self.overall is not None and any(
            s.fallback and abs(s.p_correct - self.overall) < 1e-9 for s in self.syllables
        )


# ---- reading and caching ----------------------------------------------------------------------


def read_wav(path: Path, name: str) -> tuple[bytes, np.ndarray]:
    """The WAV file's bytes (for the cache key) and its 16 kHz mono samples as float32. `name`
    (a clip id) prefixes every `EvalError`."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise EvalError(f"{name}: cannot read {path}: {e.strerror or e}") from e
    try:
        with strict_wav_warnings():
            rate, samples = wavfile.read(io.BytesIO(data))
    except (ValueError, struct.error, wavfile.WavFileWarning) as e:
        raise EvalError(f"{name}: {path} is not a readable WAV file: {e}") from e
    if rate != TARGET_SR:
        raise EvalError(f"{name}: {path} is sampled at {rate} Hz, expected {TARGET_SR} Hz (run `tkh ingest`)")
    if samples.ndim != 1:
        raise EvalError(f"{name}: {path} is not mono (run `tkh ingest`)")
    return data, to_float32(samples)


def tonalkit_py_version() -> str:
    try:
        return metadata.version("tonalkit-py")
    except metadata.PackageNotFoundError:
        return "unknown"


@cache
def tonalkit_py_fingerprint() -> str:
    """The installed tonalkit_py's version and a hash of its files. The version alone would not
    change when the Rust code does, so a rebuilt extension must also invalidate the cache (and a
    report names the build it came from by this)."""
    h = hashlib.sha256()
    package = Path(tonalkit_py.__file__).resolve().parent
    for f in sorted(p for p in package.iterdir() if p.suffix in {".so", ".pyd", ".dylib"}):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return f"{tonalkit_py_version()}+{h.hexdigest()}"


def _cache_key(wav: bytes, register_json: str | None, f0_identity: str | None = None) -> str:
    """sha256 over the WAV bytes, the register JSON, the tonalkit_py version and, for an f0
    provider, its name and version (each length-prefixed so the parts cannot run into each other).
    Without a provider the key is what it was before providers existed."""
    parts = [wav, (register_json or "").encode(), tonalkit_py_fingerprint().encode()]
    if f0_identity is not None:
        parts.append(f0_identity.encode())
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.hexdigest()


def _read_cached(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
        json.loads(text)
    except (OSError, ValueError):
        return None  # missing or corrupt: recompute
    return text


def _write_cached(path: Path, text: str) -> None:
    write_text_atomic(path, text)  # a reader never sees a half-written entry


# ---- grading ----------------------------------------------------------------------------------


def base_accent(pack_toml: str) -> str:
    try:
        pack = tomllib.loads(pack_toml)
    except tomllib.TOMLDecodeError as e:
        raise EvalError(f"the pack is not valid TOML: {e}") from e
    accent = pack.get("pack", {}).get("base_accent")
    if not isinstance(accent, str):
        raise EvalError("the pack has no [pack] base_accent; pass an accent explicitly")
    return accent


def _measured_kind(measured: str | dict) -> str:
    """ "Full", "Partial" or "NotMeasured" from tonalkit's serde form (a string or a one-key map)."""
    return measured if isinstance(measured, str) else next(iter(measured))


def _measured_issues(measured: str | dict) -> list[str]:
    """The `MeasureIssue` names of tonalkit's serde form: a `Partial`'s issues, a `NotMeasured`'s
    one issue, none for `Full`."""
    if isinstance(measured, str):
        return []
    ((kind, body),) = measured.items()
    return list(body.get("issues", [])) if kind == "Partial" else [body["issue"]]


def analyze_pcm(name: str, pcm: np.ndarray, register_json: str | None = None, f0: str | None = None) -> str:
    """`tonalkit_py.analyze` of 16 kHz samples, with the f0 track of the provider `f0` (None:
    tonalkit's own pYIN). A tonalkit or provider failure is an `EvalError` naming `name`."""
    try:
        f0_json = None if f0 is None else pitch_tracks.provider_track(f0, pcm)
        return tonalkit_py.analyze(pcm, TARGET_SR, register_json, f0_json)
    except ValueError as e:
        raise EvalError(f"{name}: {e}") from e


def grading_target(accent: str) -> dict:
    """The tonalkit `GradingTarget` JSON object for `accent`: no imprint style."""
    return {"accent": accent, "style": None, "style_weight": 0.0}


@dataclass
class Grader:
    pack_toml: str
    calib_json: str | None
    accent: str
    root: Path
    cache_dir: Path | None  # None: no cache
    f0: str | None = None  # a name in `pitch_tracks.EXTERNAL_PROVIDERS`; None: tonalkit's own pYIN
    # Per speaker (`Clip.speaker`): the accent their clips are graded against (R82); `accent` for
    # a speaker not in it.
    accents: Mapping[str, str] | None = None
    # `nn.neural.NeuralEvidence`: the model's p(intended tone) per syllable as Evidence::Neural (R142)
    neural: object | None = None
    # `segmentation.Segmentation`: nucleus settings applied to each analysis after the cache (R154).
    # Its decode settings are the caller's to put into `calib_json`.
    segmentation: object | None = None

    def _segmented(self, analysis_json: str) -> str:
        return analysis_json if self.segmentation is None else self.segmentation.analysis(analysis_json)  # type: ignore[attr-defined]

    def accent_of(self, clip: Clip) -> str:
        return (self.accents or {}).get(clip.speaker, self.accent)

    def analysis(
        self,
        clip: Clip,
        register_json: str | None,
        audio: tuple[bytes, np.ndarray] | None = None,
    ) -> str:
        """The clip's Analysis JSON, from the cache if it is there. `audio` is the clip's
        `read_wav` if the caller has already read it."""
        wav, pcm = audio if audio is not None else read_wav(self.root / clip.path, clip.id)
        entry = None
        if self.cache_dir is not None:
            identity = None if self.f0 is None else pitch_tracks.provider_identity(self.f0)
            entry = self.cache_dir / f"{_cache_key(wav, register_json, identity)}.json"
            if (text := _read_cached(entry)) is not None:
                return self._segmented(text)
        text = analyze_pcm(clip.id, pcm, register_json, self.f0)
        if entry is not None:
            _write_cached(entry, text)
        return self._segmented(text)

    def grade(self, clip: Clip, register_json: str | None) -> tuple[Result, dict]:
        """The clip's `Result` and the raw assessment (whose `register_update` chains registers)."""
        return self.assess(clip, self.analysis(clip, register_json))

    def grade_pcm(self, clip: Clip, pcm: np.ndarray, register_json: str | None = None) -> tuple[Result, dict]:
        """Like `grade`, for samples in memory: `clip.path` is not read and nothing is cached."""
        return self.assess(clip, self._segmented(analyze_pcm(clip.id, pcm, register_json, self.f0)))

    def assess(self, clip: Clip, analysis_json: str) -> tuple[Result, dict]:
        request = {
            "grading": grading_target(self.accent_of(clip)),
            "intended": json.loads(to_candidate_json(clip.intended)),
            "distractors": [json.loads(to_candidate_json(d)) for d in clip.distractors],
            "external": [],
            "compare_accents": [],
        }
        if self.neural is not None:
            try:
                request["external"] = self.neural.evidence(  # type: ignore[attr-defined]
                    analysis_json, self.pack_toml, self.calib_json, request["grading"], clip.intended
                )
            except ValueError as e:
                raise EvalError(f"{clip.id}: neural evidence: {e}") from e
        try:
            assessed = tonalkit_py.assess(analysis_json, self.pack_toml, self.calib_json, json.dumps(request))
        except ValueError as e:
            raise EvalError(f"{clip.id}: {e}") from e
        assessment = json.loads(assessed)
        analysis = json.loads(analysis_json)
        source = analysis["register_source"]
        result = Result(
            id=clip.id,
            set=clip.set,
            pair=clip.pair,
            label=clip.label,
            speaker=clip.speaker,
            overall=assessment["overall"],
            intended_rank=assessment["intended_rank"],
            margin_llr=assessment["margin_llr"],
            syllables=[
                Syllable(
                    expected=s["expected"],
                    heard=s["heard"],
                    p_correct=s["p_correct"],
                    distance=s["distance"],
                    measured=_measured_kind(s["measured"]),
                    deltas=[(d["kind"], d["amount"]) for d in s["deltas"]],
                    issues=_measured_issues(s["measured"]),
                )
                for s in assessment["syllables"]
            ],
            register_source=_REGISTER_SOURCES.get(source, source.lower()),
            issues=list(analysis["issues"]),
        )
        return result, assessment


def _chain_registers(clips: list[Clip], grader: Grader) -> tuple[dict[str, str | None], dict[str, Result]]:
    """Each speaker's register after their `register` clips, and those clips' results.

    A speaker's register clips are graded in manifest order, each analysed with the register
    learnt from the ones before it; a clip that measured nothing teaches nothing. A speaker with
    no register clips maps to None."""
    by_id: dict[str, Result] = {}
    registers: dict[str, str | None] = {}
    for speaker in dict.fromkeys(c.speaker for c in clips):
        register_json: str | None = None
        for clip in (c for c in clips if c.speaker == speaker and c.set == "register"):
            result, assessment = grader.grade(clip, register_json)
            by_id[clip.id] = result
            update = assessment["register_update"]
            if update["n_syllables"] > 0:  # nothing measured: there is nothing to learn from
                register_json = canonical_register(update)
        registers[speaker] = register_json
    return registers, by_id


def speaker_registers(clips: list[Clip], grader: Grader) -> dict[str, str | None]:
    """Each speaker's register as tonalkit `Register` JSON (None if they have no register clips or
    none measured anything): what `run` analyses that speaker's other clips with."""
    return _chain_registers(clips, grader)[0]


REGISTER_FROM = ("drill", "speaker", "rolling", "rolling-lite")
REGISTER_HELP = {
    "drill": "each speaker's register drill clips (R46)",
    "speaker": "each clip's speaker's other clips, pooled (R107)",
    "rolling": "the drill, then the speaker's earlier clips in reading order, time-weighted (R111)",
    "rolling-lite": "the drill, then the speaker's earlier clips in reading order, time-weighted on "
    "the register's four numbers alone (R120)",
}
ROLLING = ("rolling", "rolling-lite")  # the register sources that roll under `rolling_register`


def clip_registers(
    clips: list[Clip], grader: Grader, register_from: str
) -> tuple[dict[str, str | None], dict[str, Result]]:
    """Clip id -> the register JSON its clip is graded with, and the results already graded on
    the way. `drill` (R46): each speaker's register after their `register` clips, which are
    graded on the way. `speaker` (ruling R107): each clip's from the same speaker's other clips,
    pooled (`speaker_register.leave_one_out_registers`). `rolling` (ruling R111): each clip's
    rolled from the drill and the speaker's earlier clips only (`rolling_register`), every clip
    graded on the way; `rolling-lite` (ruling R120) the same with the four-number register."""
    if register_from in ROLLING:
        return rolling_register.rolling_registers(clips, grader, lite=register_from == "rolling-lite")
    if register_from == "speaker":
        registers = speaker_register.leave_one_out_registers(clips, lambda c: json.loads(grader.analysis(c, None)))
        return registers, {}
    registers, by_id = _chain_registers(clips, grader)
    return {c.id: registers[c.speaker] for c in clips}, by_id


def run(
    clips: list[Clip],
    pack_toml: str,
    calib_json: str | None,
    accent: str | None,
    *,
    root: str | Path = ".",
    cache_dir: str | Path | None = None,
    use_cache: bool = True,
    f0: str | None = None,
    register_from: str = "drill",
    accents: Mapping[str, str] | None = None,
    neural: object | None = None,
    segmentation: object | None = None,
) -> list[Result]:
    """Grade `clips`, returning one `Result` per clip in the same order.

    `accent` defaults to the pack's `base_accent`; `accents` (speaker id to accent, R82) overrides
    it for the speakers it names. Each clip's `path` is relative to `root`.
    Analyses are cached under `cache_dir` (default `DEFAULT_CACHE_DIR`) unless `use_cache` is
    false. `f0` names the pitch provider whose track tonalkit analyses (one of
    `pitch_tracks.EXTERNAL_PROVIDERS`); None is tonalkit's own pYIN. `register_from` says where a
    clip's register comes from (`clip_registers`). Raises `EvalError` (naming the clip) if a clip
    cannot be read or graded, or if `f0` or `register_from` is unknown.
    """
    if register_from not in REGISTER_FROM:
        known = ", ".join(REGISTER_FROM)
        raise EvalError(f"unknown register source {register_from!r} (known: {known})")
    if f0 is not None and f0 not in pitch_tracks.EXTERNAL_PROVIDERS:
        known = ", ".join(pitch_tracks.EXTERNAL_PROVIDERS)
        raise EvalError(f"unknown f0 provider {f0!r} (known: {known})")
    seen: set[str] = set()
    for clip in clips:
        if clip.id in seen:
            raise EvalError(f"duplicate clip id {clip.id!r}")
        seen.add(clip.id)

    grader = Grader(
        pack_toml=pack_toml,
        calib_json=calib_json,
        accent=accent or base_accent(pack_toml),
        root=Path(root),
        cache_dir=Path(cache_dir or DEFAULT_CACHE_DIR) if use_cache else None,
        f0=f0,
        accents=accents,
        neural=neural,
        segmentation=segmentation,
    )

    registers, by_id = clip_registers(clips, grader, register_from)
    for clip in clips:
        if clip.id not in by_id:
            by_id[clip.id] = grader.grade(clip, registers[clip.id])[0]
    return [by_id[c.id] for c in clips]


# ---- tkh eval ---------------------------------------------------------------------------------


def register_context(register_from: str, pack_toml: str, calib_json: str | None) -> str:
    """What a report says about where each clip's register came from; for `rolling` and
    `rolling-lite`, with the calibration's parameters."""
    if register_from not in ROLLING:
        return REGISTER_HELP[register_from]
    p = json.loads(tonalkit_py.rolling_params(pack_toml, calib_json))
    half_life = "no decay" if p["half_life_s"] is None else f"half-life {p['half_life_s']:g} s of voiced speech"
    cap = "no cap" if p["max_share"] is None else f"at most {p['max_share']:g} of a full pool per clip"
    return f"{REGISTER_HELP[register_from]}: {half_life}, {cap}"


def sentence_note(sentences: metrics.SentenceAccuracy | None) -> str:
    """`, sentence tone accuracy 0.812 (n heard syllables), tone-ID 0.700 (m measured syllables)` for
    the summary line: each part only when it has syllables, so possibly nothing."""
    if sentences is None:
        return ""
    note = ""
    if sentences.accuracy is not None:
        note += f", sentence tone accuracy {sentences.accuracy:.3f} ({sentences.heard} heard syllables)"
    if sentences.measured_accuracy is not None:
        note += f", tone-ID {sentences.measured_accuracy:.3f} ({sentences.measured} measured syllables)"
    return note


def pack_inventory(pack_toml: str) -> list[str]:
    """The pack's tone ids, in its order."""
    return [str(t["id"]) for t in tomllib.loads(pack_toml).get("tone", [])]


def _graded_pack(pack_toml: str, threshold: float | None) -> tuple[str, str]:
    """The pack text to grade with, and how the report says its heard threshold (R136)."""
    own = calibration.heard_threshold(pack_toml)
    if threshold is None:
        return pack_toml, f"{own:g} (the pack's)"
    return calibration.with_heard_threshold(pack_toml, threshold), f"{threshold:g} (--heard-threshold; the pack says {own:g})"


def _threshold(text: str) -> float:
    """argparse type for --heard-threshold: a number in [0, 1]."""
    try:
        p = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not (math.isfinite(p) and 0.0 <= p <= 1.0):
        raise argparse.ArgumentTypeError(f"must be in [0, 1], got {text}")
    return p


class NeuralOptionError(ValueError):
    """--neural and --beta-neural used apart, or a model that does not fit the pack."""


def _neural(args: argparse.Namespace, pack_toml: str, calib_json: str | None) -> tuple[object | None, str | None, str]:
    """The neural evidence, the calibration to grade with, and the report's note (R142)."""
    if args.neural is None and args.beta_neural is None:
        return None, calib_json, ""
    if args.neural is None:
        raise NeuralOptionError("--beta-neural weighs the evidence of a model: give the model with --neural DIR")
    if args.beta_neural is None:
        raise NeuralOptionError("--neural needs its fusion weight: give --beta-neural B (0 grades as without it)")
    from .nn.neural import NeuralEvidence, with_beta_neural

    try:
        neural = NeuralEvidence.load(args.neural)
        neural.check_pack(pack_toml)
        calib = with_beta_neural(calib_json, args.beta_neural)
    except ValueError as e:
        raise NeuralOptionError(str(e)) from e
    note = f"{neural.tag} from {args.neural}, β_nn {args.beta_neural:g} (given, not fitted: a diagnostic, R142)"
    return neural, calib, note


def _run(args: argparse.Namespace) -> int:
    try:
        data_register = clearance.read_register(args.register)
        given = eval_input(args, data_register)
        clips, cleared = given.clips, given.cleared
        files = calibration.load(args.pack, args.calib)
        pack_toml, threshold_note = _graded_pack(files.pack_toml, args.heard_threshold)
        neural, calib_json, neural_note = _neural(args, files.pack_toml, files.calib_json)
        seg = None if args.segmentation is None else segmentation.load(args.segmentation)
        if seg is not None:
            calib_json = seg.calib(calib_json)
        results = run(
            clips,
            pack_toml,
            calib_json,
            args.accent,
            root=given.root,
            use_cache=not args.no_cache,
            register_from=args.register_from,
            accents=given.accents,
            neural=neural,
            segmentation=seg,
        )
        # No gate clips (a public corpus's sentences, R121): no pairs, so no verdict and no θ.
        gate = metrics.loo_gate(results) if metrics.has_gate_clips(results) else None
        theta = None if gate is None else gate.median_threshold
        sentences = metrics.sentence_accuracy(results)
        report.write(
            args.report,
            gate,
            metrics.candidate_id_accuracy(results),
            metrics.count_robustness(results, theta),
            metrics.failures(results, gate, theta),
            clearance=cleared,
            n_minimal=given.sets.get("diag_minimal", 0),
            n_count=given.sets.get("diag_count", 0),
            results=results,
            sentences=sentences,
            tones=pack_inventory(pack_toml),
            context={
                **given.context,
                "data register": str(args.register or clearance.default_register()),
                **files.context(),
                "heard threshold": threshold_note,
                **({"neural evidence": neural_note} if neural_note else {}),
                **({"segmentation": f"{seg.label()} from {args.segmentation} (R154)"} if seg is not None else {}),
                "register": register_context(args.register_from, files.pack_toml, files.calib_json),
                "clips": ", ".join(f"{name} {n}" for name, n in given.sets.items()),
                "tonalkit-py": tonalkit_py_fingerprint(),
            },
        )
        if args.results:
            document = eval_results.results_document(
                results, register_from=args.register_from, tonekit_py=tonalkit_py_fingerprint()
            )
            eval_results.write_results(args.results, document)
    except (
        ManifestError,
        EvalError,
        NoClipsError,
        SelectionError,
        RegistryError,
        PackError,
        metrics.MetricsError,
        provenance.ProvenanceError,
        SessionOrderError,
        NeuralOptionError,
        segmentation.SegmentationError,
        OSError,
    ) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if gate is None:
        print(f"S1: no verdict (no gate clips){sentence_note(sentences)}; report written to {args.report}")
        if args.results:
            print(f"per-clip results written to {args.results}")
        return 0
    numbers = f"CA {gate.ca:.3f}, WA {gate.wa:.3f}"
    if cleared.verdict:
        verdict = "PASS" if gate.passed else "FAIL"
        print(f"S1: {verdict} ({numbers}); report written to {args.report}")
    else:  # not a verdict: the label says so, and the numbers are only numbers
        print(f"S1: {cleared.label}; {numbers}; report written to {args.report}")
    if given.refusal is not None:
        print("\n".join(["not a gate verdict, because:"] + [f"  {p}" for p in given.refusal.problems]))
    if args.results:
        print(f"per-clip results written to {args.results}")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "eval",
        aliases=["evaluate"],
        help="grade the corpus, compute the leave-one-pair-out gate and write a report",
    )
    clips = p.add_mutually_exclusive_group(required=True)
    clips.add_argument("--manifest", help="corpus manifest (JSONL); clip paths are relative to its directory")
    add_select_option(clips, "every split")
    add_data_option(p)
    p.add_argument("--pack", required=True, help="language pack TOML (e.g. packs/cmn/cmn.toml)")
    p.add_argument(
        "--calib",
        help="calibration JSON (default: <pack stem>.calib.json beside the pack if it exists, "
        "as the tonalkit CLI does, else tonalkit's compiled-in default)",
    )
    p.add_argument(
        "--accent",
        help="accent to grade every clip against (default: with --manifest the pack's base accent; with --select "
        "each speaker's accent from its corpus.toml, else the default for where they grew up hearing the lect)",
    )
    p.add_argument("--report", required=True, help="markdown report to write")
    p.add_argument("--segmentation", metavar="FILE",
                   help="segmentation settings (tkh nn segtune's tonalkit.segmentation.v1) to grade with instead of the "
                        "engine's defaults (R154): a diagnostic, never the shipped engine")  # fmt: skip
    p.add_argument(
        "--register",
        help="data register deciding which clip sources may back a verdict "
        "(default: data-register.csv at the repository root)",
    )
    p.add_argument(
        "--allow-synthetic",
        action="store_true",
        help="smoke run: grade synthetic clips and label the report SMOKE (synthetic) instead of "
        "NOT A GATE; it never issues a PASS or FAIL",
    )
    p.add_argument(
        "--results",
        metavar="PATH",
        help="also write every clip's grading as JSON (tonekit.eval-results.v1), e.g. for tkh review; "
        "it lists clips by id, so keep it under the data root like the report",
    )
    p.add_argument("--no-cache", action="store_true", help="neither read nor write the analysis cache")
    p.add_argument(
        "--neural",
        metavar="DIR",
        help="also fuse a trained tone model's evidence (a directory tkh nn train wrote); needs --beta-neural (R142)",
    )
    p.add_argument(
        "--beta-neural",
        type=float,
        metavar="B",
        help="the neural evidence's fusion weight β_nn, replacing the calibration's (0 grades as without it)",
    )
    p.add_argument(
        "--heard-threshold",
        type=_threshold,
        metavar="P",
        help="grade with the pack's heard_threshold replaced by P in [0, 1] (R136); 0 hears every measured "
        "syllable as its most likely tone, so sentence tone-ID is an argmax (default: the pack's)",
    )
    p.add_argument(
        "--register-from",
        choices=REGISTER_FROM,
        default="drill",
        help="where a clip's register comes from: the speaker's register drill clips (drill, R46, "
        "the default), all of the speaker's other clips, pooled (speaker, R107), or the drill and "
        "the speaker's earlier clips in reading order, time-weighted under the calibration's "
        "rolling_register (rolling, R111; rolling-lite keeps only the register's four numbers, "
        "R120)",
    )
    p.add_argument(
        "--speaker",
        action="append",
        help="grade only this speaker's clips (repeatable; corpus/speaker with --select), e.g. to score a fit on "
        "the speakers it was not fitted on",
    )
    p.set_defaults(func=_run)
