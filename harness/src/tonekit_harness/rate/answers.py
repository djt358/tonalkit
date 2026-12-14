"""A rater's answers read back (ruling R133): checked against the batch they answer, compared
syllable by syllable with the tones the corpus says were spoken, and written up as a report under
the data root (`reports/rate-<batch>.md`, which purge removes with the other reports that name a
session). A copy of the answers is kept with the batch."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from ..atomic import write_text_atomic
from .agreement import cohen_kappa
from .batch import RateError, batch_dir, read_key

ANSWERS_SCHEMA = "tonekit.rater-answers.v1"
CANT_TELL = "?"


@dataclass(frozen=True)
class Disagreement:
    clip: str
    syllable: int  # from 0
    corpus: str  # the tone the corpus says was spoken
    rater: str


@dataclass(frozen=True)
class Outcome:
    batch: str
    compared: int  # syllables both labelled with a tone
    agreed: int
    cant_tell: int
    unanswered: int
    kappa: float | None
    disagreements: list[Disagreement]
    report: Path
    flagged: int = 0  # clips left for another listen (R136)


def _load(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RateError(f"{path}: cannot read the answers: {e}") from e
    if not isinstance(doc, dict) or doc.get("schema") != ANSWERS_SCHEMA:
        raise RateError(f"{path}: not a {ANSWERS_SCHEMA} file")
    if not isinstance(doc.get("batch"), str) or not isinstance(doc.get("answers"), list):
        raise RateError(f"{path}: the answers need a batch and a list of answers")
    return doc


def _checked(doc: dict, key: dict, tone_ids: set[str]) -> dict[str, list[str | None]]:
    """The answers by clip number, each checked against the key: a number the batch has, once,
    one entry per syllable, each a tone id, "?" (can't tell) or null (not answered)."""
    out: dict[str, list[str | None]] = {}
    for a in doc["answers"]:
        if not isinstance(a, dict) or not isinstance(a.get("n"), int) or not isinstance(a.get("tones"), list):
            raise RateError(f"answer {a!r}: needs a clip number n and a list of tones")
        n = str(a["n"])
        if n not in key["clips"]:
            raise RateError(f"answer for clip {n}: batch {key['batch']} has no such clip")
        if n in out:
            raise RateError(f"clip {n} is answered twice")
        expected = len(key["clips"][n]["tones"])
        if len(a["tones"]) != expected:
            raise RateError(f"clip {n}: {len(a['tones'])} answers for {expected} syllables")
        for t in a["tones"]:
            if t is not None and t != CANT_TELL and t not in tone_ids:
                raise RateError(f"clip {n}: {t!r} is not a tone, {CANT_TELL!r} or null")
        out[n] = a["tones"]
    return out


def _pct(a: int, b: int) -> str:
    return "n/a" if b == 0 else f"{100 * a / b:.1f}%"


def _report(o: Outcome, key: dict, answered_clips: int) -> str:
    kappa = "n/a" if o.kappa is None else f"{o.kappa:.3f}"
    lines = [
        f"# Second rater: batch {o.batch}",
        "",
        f"Rater {key['rater']}, corpus {key['corpus']}: {answered_clips} of {len(key['clips'])} clips answered.",
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| Syllables compared (both gave a tone) | {o.compared} |",
        f"| Agreement with the corpus's labels | {_pct(o.agreed, o.compared)} ({o.agreed}/{o.compared}) |",
        f"| Cohen's kappa | {kappa} |",
        f"| Can't tell | {o.cant_tell} |",
        f"| Not answered | {o.unanswered} |",
        "",
        "## Disagreements",
        "",
    ]
    if not o.disagreements:
        lines.append("None.")
    else:
        lines += ["| Clip | Syllable | Corpus says | Rater heard |", "|---|---|---|---|"]
        lines += [f"| {d.clip} | {d.syllable + 1} | {d.corpus} | {d.rater} |" for d in o.disagreements]
        lines += ["", "Listen to these with `tkh review`, and relabel what the corpus has wrong."]
    return "\n".join(lines) + "\n"


def import_answers(root: Path, path: Path, *, now: datetime | None = None) -> Outcome:
    """Read the answers file `path` for a batch under the data root `root`, compare it with the
    batch's key, write the report and keep a copy of the answers with the batch. Raises
    `RateError` (nothing written) when the file or its batch cannot be read or they disagree."""
    doc = _load(path)
    d = batch_dir(root, doc["batch"])
    if not d.is_dir():
        raise RateError(f"no batch {doc['batch']!r} under {root}")
    key = read_key(d)
    answers = _checked(doc, key, set(key.get("tone_ids") or []))
    pairs, disagreements, cant, missing = [], [], 0, 0
    for n, tones in sorted(answers.items(), key=lambda x: int(x[0])):
        entry = key["clips"][n]
        for i, (said, heard) in enumerate(zip(entry["tones"], tones, strict=True)):
            if heard is None:
                missing += 1
            elif heard == CANT_TELL:
                cant += 1
            else:
                pairs.append((said, heard))
                if said != heard:
                    disagreements.append(Disagreement(entry["clip"], i, said, heard))
    report = root / "reports" / f"rate-{doc['batch']}.md"
    outcome = Outcome(
        batch=doc["batch"],
        compared=len(pairs),
        agreed=sum(a == b for a, b in pairs),
        cant_tell=cant,
        unanswered=missing,
        kappa=cohen_kappa(pairs),
        disagreements=disagreements,
        report=report,
    )
    flagged = len({d.clip for d in disagreements})
    outcome = replace(outcome, flagged=flagged)
    touched = sum(any(t is not None for t in tones) for tones in answers.values())
    write_text_atomic(report, _report(outcome, key, touched))
    # When it was imported: a decision DJ makes after this clears the clip's re-listen flag (R136).
    kept = doc | {"imported_at": (now or datetime.now(UTC)).isoformat(timespec="seconds")}
    write_text_atomic(d / "answers.json", json.dumps(kept, ensure_ascii=False, indent=1) + "\n")
    return outcome
