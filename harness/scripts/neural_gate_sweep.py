"""The volunteer gate graded with neural evidence at several fusion weights (R142): a diagnostic,
not a fit.

`tkh eval ... --neural MODEL --beta-neural B` once per weight in `--betas` (0 first: the gate
without the model), then `summary.md`: CA, WA, unscored clips and pair rank (the share of pairs
whose correct clip scores above its wrong one) per weight. β_nn is not fitted: the volunteer calib
split, where it would be fitted (R139), has no speakers yet. Reading the best row off this table
picks β on the gate itself, so no row is a gate verdict.

From harness/, with every tkh eval option after the script's own:

    uv run python scripts/neural_gate_sweep.py --neural ~/tonekit-data/nn/models/real \\
        --out ~/tonekit-data/reports/nn/gate-sweep -- \\
        --data ~/tonekit-data --select volunteers-s05-v1 --pack ../packs/cmn/cmn.toml --register-from rolling

Reports name sessions, so `--out` belongs under the data root."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from tonekit_harness import cli, metrics
from tonekit_harness.eval_results import load_results
from tonekit_harness.evaluate import Result

DEFAULT_BETAS = (0.0, 0.25, 0.5, 1.0, 2.0)


def _betas(text: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a comma-separated list of numbers: {text!r}") from None
    if any(v < 0 for v in values):
        raise argparse.ArgumentTypeError("weights must be 0 or more")
    return tuple(sorted(set(values) | {0.0}))


def parse_args(argv: Sequence[str] | None) -> tuple[argparse.Namespace, list[str]]:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--neural", required=True, metavar="DIR", help="a directory tkh nn train wrote")
    p.add_argument("--out", required=True, type=Path, help="where the reports and summary.md go")
    p.add_argument("--betas", type=_betas, default=DEFAULT_BETAS, help="comma-separated weights (0 is always run)")
    args, rest = p.parse_known_args(argv)
    if rest and rest[0] == "--":
        rest = rest[1:]
    for own in ("--neural", "--beta-neural", "--report", "--results"):
        if own in rest:
            p.error(f"{own} is set by the sweep; leave it out of the tkh eval options")
    return args, rest


def _results(path: Path) -> list[Result]:
    return [
        Result(c.id, c.set, c.pair, c.label, c.speaker, c.overall, c.intended_rank, c.margin_llr or 0.0,
               [s.syllable() for s in c.syllables], c.register_source, list(c.issues))  # fmt: skip
        for c in load_results(path).clips
    ]


def pair_rank(results: Sequence[Result]) -> float | None:
    """The share of gate pairs whose correct clip's overall beats its wrong clip's (no score loses)."""
    by_pair: dict[str, dict[str, float]] = {}
    for r in results:
        if r.set == "gate" and r.pair is not None:
            score = float("-inf") if r.overall is None else r.overall
            by_pair.setdefault(r.pair, {})["correct" if r.label == "correct" else "wrong"] = score
    pairs = [p for p in by_pair.values() if set(p) == {"correct", "wrong"}]
    if not pairs:
        return None
    return sum(p["correct"] > p["wrong"] for p in pairs) / len(pairs)


def row(beta: float, results: Sequence[Result]) -> str:
    gate = metrics.loo_gate(results)
    rank = pair_rank(results)
    return (
        f"| {beta:g} | {gate.ca:.3f} | {gate.wa:.3f} | {len(gate.rejected_none)} | "
        f"{'n/a' if rank is None else f'{rank:.3f}'} | beta-{beta:g}.md |"
    )


def main(argv: Sequence[str] | None = None) -> int:
    args, rest = parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Volunteer gate with neural evidence (diagnostic sweep, R142)",
        "",
        f"- model: {args.neural}",
        f"- tkh eval options: {' '.join(rest)}",
        "- β_nn given, not fitted: choosing the best row picks β on the gate itself, so no row is a verdict",
        "",
        "| β_nn | CA | WA | Unscored clips | Pair rank | Report |",
        "|---|---|---|---|---|---|",
    ]
    for beta in args.betas:
        stem = args.out / f"beta-{beta:g}"
        argv_eval = ["eval", *rest, "--neural", args.neural, "--beta-neural", str(beta),
                     "--report", f"{stem}.md", "--results", f"{stem}.results.json"]  # fmt: skip
        print(f"$ tkh {' '.join(argv_eval)}", flush=True)
        if (code := cli.main(argv_eval)) != 0:
            print(f"error: tkh eval failed (exit {code}) at β_nn {beta:g}", file=sys.stderr)
            return 1
        try:
            lines.append(row(beta, _results(Path(f"{stem}.results.json"))))
        except metrics.MetricsError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    text = "\n".join(lines) + "\n"
    (args.out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
