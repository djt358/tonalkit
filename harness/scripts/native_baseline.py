"""The native Mandarin baseline (ruling R136): how well tonalkit identifies the tones native speakers
actually said, on AISHELL-3.

1. `tkh adapt aishell3 SRC` (skipped when the data root already has the `aishell3` corpus).
2. `tkh fit --select aishell3:calib`: the calibration and the pack's tone templates, fitted on the
   calib speakers (60% of speakers by hash, R69).
3. `tkh eval --select aishell3:<split>` four times: the seed pack and the fitted pack, each at the
   pack's heard threshold and at `--heard-threshold 0` (argmax: every measured syllable is heard
   as its most likely tone).
4. `summary.md`: tone-ID per run, its spread over speakers, and the fitted argmax tone-ID against
   `--bar` (default 0.80; below it, the plan moves to a small supervised classifier).

From harness/, with the extracted download (about 19 GB as .tgz; `data_aishell3/`):

    uv run python scripts/native_baseline.py ~/Downloads/data_aishell3 --per-speaker 40

Everything is written under the data root (default $TONEKIT_DATA, else ~/tonekit-data):
reports name clips and speakers, so they stay out of the repository. Analyses are cached, so a
second run (another split, more fit rounds) only re-grades.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from tonekit_harness import cli, metrics
from tonekit_harness.contracts.registry import data_root
from tonekit_harness.eval_results import load_results
from tonekit_harness.evaluate import Result
from tonekit_harness.repo import repo_root

CORPUS = "aishell3"
REGISTER_FROM = "speaker"  # sentences have no register drill: pool each speaker's other clips (R107)
RUNS = (  # (name, label, fitted?, argmax?)
    ("seed", "seed pack", False, False),
    ("seed-argmax", "seed pack", False, True),
    ("fitted", "fitted pack", True, False),
    ("fitted-argmax", "fitted pack", True, True),
)


def _bar(text: str) -> float:
    try:
        p = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0.0 < p <= 1.0:
        raise argparse.ArgumentTypeError(f"must be in (0, 1], got {text}")
    return p


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("src", type=Path, help="the extracted AISHELL-3 download (data_aishell3/)")
    p.add_argument("--data", type=Path, help="data root (default: $TONEKIT_DATA, else ~/tonekit-data)")
    p.add_argument("--out", type=Path, help="where reports go (default: <data>/reports/native-baseline)")
    p.add_argument("--limit-speakers", type=int, metavar="N", help="adapt only the first N speakers by id")
    p.add_argument("--per-speaker", type=int, metavar="N", help="adapt only each speaker's first N utterances by id")
    p.add_argument("--eval-split", default="dev", choices=("dev", "heldout"), help="speakers graded (default dev)")
    p.add_argument("--rounds", type=int, default=2, help="tkh fit rounds (default 2)")
    p.add_argument("--bar", type=_bar, default=0.80, help="argmax tone-ID the fitted pack should reach (default 0.80)")
    p.add_argument("--pack", type=Path, help="seed pack (default: packs/cmn/cmn.toml)")
    return p.parse_args(argv)


def _tkh(*argv: str) -> None:
    print(f"$ tkh {' '.join(argv)}", flush=True)
    if (code := cli.main(list(argv))) != 0:
        raise SystemExit(code)


def accuracy_of(results_json: Path) -> metrics.SentenceAccuracy:
    """The sentence diagnostic of a `tkh eval --results` file."""
    found = metrics.sentence_accuracy(_results(results_json))
    if found is None:
        raise ValueError(f"{results_json}: no sentence clips")
    return found


def _results(results_json: Path) -> list[Result]:
    return [
        Result(c.id, c.set, c.pair, c.label, c.speaker, c.overall, c.intended_rank, c.margin_llr or 0.0,
               [s.syllable() for s in c.syllables], c.register_source, list(c.issues))  # fmt: skip
        for c in load_results(results_json).clips
    ]


def speaker_spread(results: Sequence[Result]) -> tuple[int, float, float, float] | None:
    """(speakers, min, median, max) of per-speaker tone-ID over speakers with a measured syllable."""
    by_speaker: dict[str, list[Result]] = defaultdict(list)
    for r in results:
        by_speaker[r.speaker].append(r)
    values = []
    for rs in by_speaker.values():
        found = metrics.sentence_accuracy(rs)
        if found is not None and found.measured_accuracy is not None:
            values.append(found.measured_accuracy)
    if not values:
        return None
    return len(values), min(values), statistics.median(values), max(values)


def verdict(value: float | None, bar: float) -> str:
    if value is None:
        return "no verdict: no syllable was measured"
    if value < bar:
        return (
            f"{value:.3f} is below the bar of {bar:.2f}: templates alone do not identify native tones well "
            "enough; the plan's fallback (a small supervised tone classifier as extra evidence) applies"
        )
    return f"{value:.3f} is at or above the bar of {bar:.2f}: templates identify native tones; no fallback needed"


def _rate(n: int, d: int) -> str:
    return f"{n / d:.3f} ({n}/{d})" if d else "n/a"


def summary(out: Path, args: argparse.Namespace) -> list[str]:
    lines = [
        "# Native Mandarin baseline (AISHELL-3)",
        "",
        f"- fitted on: {CORPUS}:calib ({args.rounds} rounds); graded: {CORPUS}:{args.eval_split}",
        f"- register: --register-from {REGISTER_FROM}",
        f"- adapted (when this run adapted): {'every speaker' if args.limit_speakers is None else f'first {args.limit_speakers} speakers by id'}"
        f", {'every utterance' if args.per_speaker is None else f'first {args.per_speaker} utterances each'}",
        "- tone-ID: measured syllables heard as the transcript's tone, over all measured syllables "
        "(not heard counts as wrong); argmax runs grade with --heard-threshold 0",
        "",
        "| Pack | Heard threshold | Tone-ID | Heard (of measured) | Speakers | Per speaker min / median / max | Report |",
        "|---|---|---|---|---|---|---|",
    ]
    fitted_argmax = None
    for name, label, _, argmax in RUNS:
        results = _results(out / f"{name}.results.json")
        found = metrics.sentence_accuracy(results)
        if found is None:
            raise ValueError(f"{name}: no sentence clips")
        spread = speaker_spread(results)
        per = "n/a" if spread is None else f"{spread[1]:.3f} / {spread[2]:.3f} / {spread[3]:.3f}"
        lines.append(
            f"| {label} | {'0 (argmax)' if argmax else 'the pack'} | "
            f"{_rate(found.measured_agreed, found.measured)} | {_rate(found.measured_heard, found.measured)} | "
            f"{0 if spread is None else spread[0]} | {per} | {name}.md |"
        )
        if name == "fitted-argmax":
            fitted_argmax = found.measured_accuracy
    lines += ["", f"Verdict (fitted pack, argmax tone-ID): {verdict(fitted_argmax, args.bar)}.", ""]
    lines += ["Per-tone recall and the confusion matrix are in each report under \"Sentence tones\".", ""]
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    repo = repo_root()
    data = data_root(args.data)
    out = args.out or data / "reports" / "native-baseline"
    seed = args.pack or repo / "packs" / "cmn" / "cmn.toml"
    try:
        if (data / "corpora" / CORPUS / "corpus.toml").is_file():
            print(f"{CORPUS} already adapted under {data}; reusing it", flush=True)
        else:
            if not args.src.is_dir():
                print(f"error: {args.src} is not a directory (tkh adapt needs the extracted data_aishell3/)",
                      file=sys.stderr)  # fmt: skip
                return 1
            limit = [] if args.limit_speakers is None else ["--limit-speakers", str(args.limit_speakers)]
            if args.per_speaker is not None:
                limit += ["--per-speaker", str(args.per_speaker)]
            _tkh("adapt", CORPUS, str(args.src), "--data", str(data), *limit)
        out.mkdir(parents=True, exist_ok=True)
        fitted, fitted_calib = out / "fitted.toml", out / "fitted.calib.json"
        _tkh(
            "fit", "--data", str(data), "--select", f"{CORPUS}:calib", "--pack", str(seed),
            "--out-calib", str(fitted_calib), "--out-pack", str(fitted), "--rounds", str(args.rounds),
            "--register-from", REGISTER_FROM,
        )  # fmt: skip
        for name, _, is_fitted, argmax in RUNS:
            pack = ["--pack", str(fitted), "--calib", str(fitted_calib)] if is_fitted else ["--pack", str(seed)]
            _tkh(
                "eval", "--data", str(data), "--select", f"{CORPUS}:{args.eval_split}", *pack,
                "--register-from", REGISTER_FROM, "--report", str(out / f"{name}.md"),
                "--results", str(out / f"{name}.results.json"), *(["--heard-threshold", "0"] if argmax else []),
            )  # fmt: skip
        text = "\n".join(summary(out, args))
    except SystemExit as e:
        print(f"error: a tkh step failed (exit {e.code}); see above", file=sys.stderr)
        return 1
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
