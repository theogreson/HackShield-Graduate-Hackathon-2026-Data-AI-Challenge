"""The jury's traceability check (EVALUATOR_GUIDE.md), on a decision picked at random.

    python scripts/traceability_check.py                    # a random claim: 4 required + 40 held-out cases
    python scripts/traceability_check.py --claim CLM-SYN-003
    python scripts/traceability_check.py --seed 7           # a reproducible random pick
    python scripts/traceability_check.py --all              # every claim, one line each

The claim is run through the whole pipeline again, then the guide's five checks:

1. list every cited evidence id;
2. check each exists in the claim's EvidenceStore;
3. show what each cited evidence and clause says, next to the conclusion. Whether it really
   supports the conclusion is a human judgement: this step prints, it does not decide (our own
   manual check is in results/citation-support-check.md);
4. check the arbiter did not receive the raw files: it takes only the store, and running it again
   on a serialized copy of the store, with every file access blocked, gives the same decision;
5. check each cited clause exists in the contract.

Exit code 1 if an automatic check (2, 4 or 5) fails.
"""

from __future__ import annotations

import argparse
import builtins
import inspect
import io
import logging
import os
import pathlib
import random
import sys
import textwrap
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vericlaim.agents.contract_rag import DEFAULT_CONTRACT, load_contract  # noqa: E402
from vericlaim.arbiter import arbitrate  # noqa: E402
from vericlaim.ingest import load_claims  # noqa: E402
from vericlaim.orchestrator import run  # noqa: E402
from vericlaim.schemas import EvidenceStore  # noqa: E402

DATASETS = [ROOT / "data/synthetic-dataset", ROOT / "eval/heldout"]


@contextmanager
def files_blocked():
    """Any attempt to read or list a file inside this block raises."""
    def forbidden(*args, **kwargs):
        raise PermissionError(f"the arbiter tried to touch the filesystem: {args[:1]}")

    saved = []
    targets = [(builtins, "open"), (io, "open"), (os, "stat"), (os, "listdir"), (os, "scandir")]
    targets += [(pathlib.Path, n) for n in ("open", "read_text", "read_bytes", "exists", "is_file", "is_dir",
                                             "iterdir", "stat")]
    for owner, name in targets:
        saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, forbidden)
    try:
        yield
    finally:
        for owner, name, original in saved:
            setattr(owner, name, original)


def all_claims() -> dict[str, tuple[Path, object]]:
    claims = {}
    for dataset in DATASETS:
        for item in load_claims(dataset):
            if item.claim is not None:
                claims[item.claim.claim_id] = (dataset, item)
    return claims


def blind_arbiter(store: EvidenceStore) -> tuple[bool, str]:
    if list(inspect.signature(arbitrate).parameters) != ["store"]:
        return False, f"arbitrate() takes {list(inspect.signature(arbitrate).parameters)}, not only the store"
    expected = arbitrate(store)
    payload = store.model_dump_json()  # only the serialized store crosses the boundary
    try:
        with files_blocked():
            again = arbitrate(EvidenceStore.model_validate_json(payload))
    except PermissionError as exc:
        return False, str(exc)
    if again != expected:
        return False, "a different decision when the files cannot be read"
    return True, "arbitrate(store) is its only input; same decision with every file access blocked"


def check(claim_id: str, dataset: Path, item, contract, verbose: bool) -> bool:
    result = run(item)
    decision, store = result.decision, result.store
    cited_ev = [c for c in decision.citations if c.startswith("ev-")]
    cited_clauses = [c for c in decision.citations if not c.startswith("ev-")]
    missing_ev = [c for c in cited_ev if not store.has(c)]
    missing_clauses = [c for c in cited_clauses if c not in contract.ids()]
    blind_ok, blind_why = blind_arbiter(store)
    ok = not missing_ev and not missing_clauses and blind_ok

    if not verbose:
        mark = "OK  " if ok else "FAIL"
        print(f"{mark} {claim_id:<12} {decision.decision}/{decision.route}, {len(cited_ev)} evidence + "
              f"{len(cited_clauses)} clause citations, missing {len(missing_ev) + len(missing_clauses)}, "
              f"blind arbiter {'yes' if blind_ok else 'NO'}")
        return ok

    rel = dataset.relative_to(ROOT).as_posix()
    amount = f", amount {decision.eligible_amount_eur:g} EUR" if decision.eligible_amount_eur is not None else ""
    print(f"Claim {claim_id} ({rel})")
    print(f"Decision: {decision.decision} / {decision.route}, fraud risk {decision.fraud_risk} "
          f"({decision.fraud_score:.2f}), rule {decision.rule}{amount}")
    print(textwrap.fill(f"Explanation: {decision.explanation}", 100, subsequent_indent="  "))

    print(f"\n1. Cited ids: {', '.join(decision.citations)}")

    status = "PASS" if not missing_ev else f"FAIL, not in the store: {', '.join(missing_ev)}"
    print(f"\n2. Each cited evidence id exists in the EvidenceStore: {len(cited_ev) - len(missing_ev)}/"
          f"{len(cited_ev)} found ({len(store.evidences)} evidences in the store)  {status}")

    print("\n3. What each citation says (does it support the conclusion? a person judges):")
    for c in cited_ev:
        if store.has(c):
            e = next(e for e in store.evidences if e.evidence_id == c)
            print(textwrap.fill(f"{c} [{e.source_type}, {e.source_ref or 'no file'}, confidence {e.confidence:g}]: "
                                f"{e.claim}", 100, initial_indent="   ", subsequent_indent="     "))
    for c in cited_clauses:
        if c in contract.ids():
            clause = contract.get(c)
            print(textwrap.fill(f"{c} [contract, {contract.ref}] {clause.title}: {clause.text}", 100,
                                initial_indent="   ", subsequent_indent="     "))

    print(f"\n4. The arbiter did not receive the raw files: {blind_why}  {'PASS' if blind_ok else 'FAIL'}")

    status = "PASS" if not missing_clauses else f"FAIL, not in the contract: {', '.join(missing_clauses)}"
    print(f"\n5. Each cited clause exists in the contract: {len(cited_clauses) - len(missing_clauses)}/"
          f"{len(cited_clauses)} found in {contract.ref} (clauses {', '.join(sorted(contract.ids()))})  {status}")

    report = result.citation_report
    print(f"\nThe citation validator on this run: {report.rejected_outputs} rejected output(s), "
          f"{report.regenerations} regeneration(s)" + (", fell back to human review" if report.fell_back else ""))
    print("RESULT: " + ("every automatic check passes" if ok else "a check FAILED"))
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--claim", help="a claim id, e.g. CLM-SYN-003 or CLM-HO-017 (default: random)")
    parser.add_argument("--seed", type=int, help="seed for the random pick")
    parser.add_argument("--all", action="store_true", help="check every claim, one line each")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.ERROR)

    claims = all_claims()
    contract = load_contract(DEFAULT_CONTRACT)
    if args.all:
        results = [check(cid, *claims[cid], contract, verbose=False) for cid in claims]
        print(f"\n{sum(results)}/{len(results)} claims pass every automatic check")
        return 0 if all(results) else 1
    if args.claim and args.claim not in claims:
        print(f"unknown claim {args.claim}; known: {', '.join(claims)}", file=sys.stderr)
        return 2
    claim_id = args.claim or random.Random(args.seed).choice(sorted(claims))
    return 0 if check(claim_id, *claims[claim_id], contract, verbose=True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
