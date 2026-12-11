"""Per-syllable observations for fitting: a forced decode of the reading each clip's speaker was
asked to produce, on the tonalkit build and pack being fitted."""

from __future__ import annotations

import json
from dataclasses import dataclass

import tonalkit_py

from ..evaluate import Grader, grading_target
from ..manifest import Clip

# How a syllable of the produced reading was measured.
SHAPE, UNPITCHED, MISSED = "shape", "unpitched", "missed"


@dataclass(frozen=True)
class Observation:
    """One syllable of a clip's produced reading."""

    clip: str
    speaker: str
    label: str  # the clip's label: "correct" or "tone_error"
    clean: bool  # the analysis has exactly one nucleus per syllable of the reading
    tone: str  # the tone the card asked for (`produced_tones`, else the intended reading's)
    index: int
    count: int
    prev: str | None  # the previous syllable's produced tone
    final: bool  # the phrase's last syllable
    kind: str  # SHAPE, UNPITCHED or MISSED
    shape: dict | None  # the ToneShape JSON when `kind` is SHAPE and it sits on a nucleus
    creaky: bool = False  # a shape whose pitch gives way to creak (`CreakyTail`, ruling R108)
    span: tuple[int, int] | None = None  # the decoded syllable's [start, end) frames

    @property
    def context(self) -> tuple[str | None, bool]:
        return self.prev, self.final


def produced(clip: Clip) -> list[str]:
    """The tones the clip's speaker was asked to produce."""
    return list(clip.produced_tones or clip.intended.tones)


def _candidate(clip: Clip, tones: list[str]) -> dict:
    return {
        "id": f"{clip.id}/produced",
        "targets": [{"tone": t, "lexical_variants": [], "label": None} for t in tones],
    }


def _issues(measured: str | dict) -> list[str]:
    if isinstance(measured, str):
        return []
    ((key, value),) = measured.items()
    return value.get("issues", []) if key == "Partial" else [value.get("issue")]


def _kind(measured: str | dict) -> str:
    if isinstance(measured, str):
        return SHAPE
    key = next(iter(measured))
    issues = _issues(measured)
    if "Unpitched" in issues:
        return UNPITCHED
    if key == "NotMeasured" or "NoNucleus" in issues:
        return MISSED
    return SHAPE


def observe_clip(clip: Clip, grader: Grader, register_json: str | None) -> list[Observation]:
    """The observations of one clip: its produced reading decoded alone, each syllable's shape
    taken from the lattice's TBU at the same span (a syllable on an extra candidate of the count
    stage has none in the lattice and is left without a shape). A clip is `clean` when its
    analysis has exactly one nucleus per syllable: then the syllables sit on the nuclei in order,
    whatever the templates being fitted say."""
    analysis = grader.analysis(clip, register_json)
    tones = produced(clip)
    grading = json.dumps(grading_target(grader.accent))
    decoded = json.loads(
        tonalkit_py.decode(
            analysis, grader.pack_toml, grader.calib_json, grading, json.dumps([_candidate(clip, tones)])
        )
    )
    lattice = json.loads(tonalkit_py.lattice(analysis, grader.pack_toml, grader.calib_json, grading))
    shapes = {(t["span"]["start_frame"], t["span"]["end_frame"]): t["shape"] for t in lattice["tbus"]}
    clean = len(json.loads(analysis)["nuclei"]) == len(tones)
    out = []
    for k, fit in enumerate(decoded["candidates"][0]["syllables"]):
        kind = _kind(fit["judgement"]["measured"])
        span = (fit["span"]["start_frame"], fit["span"]["end_frame"])
        out.append(
            Observation(
                clip=clip.id,
                speaker=clip.speaker,
                label=clip.label,
                clean=clean,
                tone=tones[k],
                index=k,
                count=len(tones),
                prev=tones[k - 1] if k else None,
                final=k + 1 == len(tones),
                kind=kind,
                shape=shapes.get(span) if kind == SHAPE else None,
                creaky=kind == SHAPE and "CreakyTail" in _issues(fit["judgement"]["measured"]),
                span=span,
            )
        )
    return out
