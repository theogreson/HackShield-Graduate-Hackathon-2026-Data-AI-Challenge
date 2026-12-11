"""Command line.

    python -m vericlaim run data/sample-claim            # one claim folder or claim JSON
    python -m vericlaim run data/synthetic-dataset       # every claim of a dataset
    python -m vericlaim run-synthetic                    # the 4 required cases + perturbations + report
    python -m vericlaim demo                             # readable walk-through of the 3 demo cases

Results go to ``results/`` (``--out`` to change it): ``<claim_id>.json`` per claim
(decision, letter, evidence store, trace). ``run-synthetic`` also writes
``example-decision.json`` and ``synthetic-test-results.md``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from vericlaim.ingest import REPO_ROOT, display_path

DEFAULT_OUT = REPO_ROOT / "results"
DEFAULT_DATASET = REPO_ROOT / "data/synthetic-dataset"


def _summary(result) -> str:
    d = result.decision
    amount = f" amount={d.eligible_amount_eur:g} EUR" if d.eligible_amount_eur is not None else ""
    return (f"{d.claim_id}: {d.decision} / {d.route} / fraud_risk={d.fraud_risk} (rule {d.rule}, "
            f"confidence {d.confidence:g}){amount} in {result.seconds * 1000:.0f} ms")


def cmd_run(args: argparse.Namespace) -> int:
    from vericlaim import orchestrator
    from vericlaim.results import write_run

    if not Path(args.path).exists():
        print(f"no such file or folder: {args.path}", file=sys.stderr)
        return 2
    out, used = Path(args.out), set()
    results = orchestrator.run_path(args.path)
    if not results:
        print(f"no claim in {args.path}", file=sys.stderr)
        return 1
    for result in results:
        path = write_run(result, out, used)
        print(_summary(result))
        print(f"  -> {display_path(path)}")
        print("  " + result.decision.explanation)
    return 0


def cmd_run_synthetic(args: argparse.Namespace) -> int:
    from vericlaim import orchestrator
    from vericlaim.perturbations import PERTURBATIONS, passed, run_perturbation
    from vericlaim.results import compare, synthetic_report, write_json, write_run

    dataset, out = Path(args.dataset), Path(args.out)
    expected = json.loads((dataset / "expected-results.json").read_text(encoding="utf-8"))
    results = orchestrator.run_path(dataset)
    by_id = {r.claim_id: r for r in results}
    ok, used = True, set()
    print("Required cases:")
    for exp in expected:
        r = by_id.get(exp["claim_id"])
        if r is None:  # the report shows it as "not run"
            ok = False
            print(f"  BAD {exp['claim_id']}: not run (missing from the dataset or unreadable)")
            continue
        match = all(compare(r.decision, exp).values())
        ok &= match
        write_run(r, out, used)
        print(f"  {'OK ' if match else 'BAD'} {_summary(r)}")
    example = out / "example-decision.json"
    wrote_example = "CLM-SYN-001" in by_id
    if wrote_example:
        write_json(example, by_id["CLM-SYN-001"].decision.model_dump(mode="json"))

    print("Perturbations (on a temporary copy of CLM-SYN-001):")
    perturbed = []
    for p in PERTURBATIONS:
        r = run_perturbation(p)
        perturbed.append((p, r))
        ok &= passed(p, r)
        print(f"  {'OK ' if passed(p, r) else 'BAD'} {p.name}: {r.decision.decision} / {r.decision.route} "
              f"(rule {r.decision.rule}) errors={[e.value for e in r.decision.error_states]}")

    report = out / "synthetic-test-results.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(synthetic_report(results, expected, perturbed), encoding="utf-8", newline="\n")
    written = [display_path(report)] + ([display_path(example)] if wrote_example else [])
    print(f"Wrote {', '.join(written)} and one <claim_id>.json per case run in {display_path(out)}/")
    print("RESULT: " + ("all checks pass" if ok else "SOME CHECKS FAIL"))
    return 0 if ok else 1


def cmd_demo(args: argparse.Namespace) -> int:
    from vericlaim import orchestrator
    from vericlaim.demo import DEMO_CASES, render, use_color

    color = use_color() and not args.no_color
    if args.path:
        if not Path(args.path).exists():
            print(f"no such file or folder: {args.path}", file=sys.stderr)
            return 2
        results = [(None, r) for r in orchestrator.run_path(args.path)]
        if args.claim:
            results = [(t, r) for t, r in results if r.claim_id in args.claim]
            if not results:
                print(f"no claim {', '.join(args.claim)} in {args.path}", file=sys.stderr)
                return 2
    else:
        cases = [c for c in DEMO_CASES if not args.case or c.key in args.case]
        results = [(c.title, c.run()) for c in cases]
    for i, (title, result) in enumerate(results):
        if i and args.pause:
            input("-- press Enter for the next case --")
        print(render(result, title=title, letter=args.letter, color=color, full=args.full))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vericlaim", description=__doc__.split("\n\n")[0])
    parser.add_argument("-v", "--verbose", action="store_true", help="show warnings (rejected outputs, retries)")
    # -v is accepted after the command too (python -m vericlaim run <path> -v); SUPPRESS keeps a -v given
    # before the command from being reset by the subcommand's default
    verbose = argparse.ArgumentParser(add_help=False)
    verbose.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS,
                         help="show warnings (rejected outputs, retries)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", parents=[verbose], help="run one claim, or every claim of a dataset folder")
    p_run.add_argument("path", help="claim folder, claim JSON, or dataset folder with claims.json")
    p_run.add_argument("--out", default=str(DEFAULT_OUT))
    p_run.set_defaults(func=cmd_run)

    p_syn = sub.add_parser("run-synthetic", parents=[verbose], help="the 4 required cases + perturbations; writes the report")
    p_syn.add_argument("--dataset", default=str(DEFAULT_DATASET))
    p_syn.add_argument("--out", default=str(DEFAULT_OUT))
    p_syn.set_defaults(func=cmd_run_synthetic)

    p_demo = sub.add_parser("demo", parents=[verbose], help="readable walk-through: agents -> evidence ids -> decision (writes nothing)")
    p_demo.add_argument("path", nargs="?", help="claim folder, claim JSON or dataset (default: the 3 demo cases)")
    p_demo.add_argument("--claim", action="append", help="with a dataset path: only this claim id (repeatable)")
    p_demo.add_argument("--case", action="append", choices=("normal", "suspect", "missing-file"),
                        help="without a path: only this demo case (repeatable)")
    p_demo.add_argument("--letter", action="store_true", help="also print the draft letter")
    p_demo.add_argument("--full", action="store_true", help="show every retrieved clause in full")
    p_demo.add_argument("--pause", action="store_true", help="wait for Enter between cases (live demo)")
    p_demo.add_argument("--no-color", action="store_true")
    p_demo.set_defaults(func=cmd_demo)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING if args.verbose else logging.ERROR, format="%(message)s")
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
