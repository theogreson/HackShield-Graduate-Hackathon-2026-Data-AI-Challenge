"""Check one PLAN.md phase: run its tests, then show what it does.

    python scripts/check_phase.py 2        # one phase
    python scripts/check_phase.py all      # every phase built so far

Each new phase adds its tests and a short demo here.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TESTS = {
    0: ["tests/test_smoke.py"],
    1: ["tests/test_schemas.py", "tests/test_decision.py", "tests/test_contract_schema.py",
        "tests/test_sample_store.py", "tests/test_zones.py"],
    2: ["tests/test_ingest.py", "tests/test_ingest_errors.py"],
    3: ["tests/test_eval_sets.py"],
    4: ["tests/test_form_agent.py", "tests/test_policy_agent.py", "tests/test_doc_agent.py",
        "tests/test_image_agent.py"],
    5: ["tests/test_contract_rag.py"],
    7: ["tests/test_fraud_consistency.py"],
    8: ["tests/test_arbiter.py", "tests/test_citations.py", "tests/test_blind_arbiter.py", "tests/test_extraction_gap.py"],
    9: ["tests/test_orchestrator.py", "tests/test_letter.py", "tests/test_e2e.py", "tests/test_perturbations.py",
        "tests/test_results.py"],
    10: ["tests/test_run_eval.py"],
    11: ["tests/test_demo.py"],
    12: ["tests/test_probes.py", "tests/test_report.py"],
}


def title(text: str) -> None:
    print(f"\n=== {text} " + "=" * max(0, 70 - len(text)))


def run_tests(phase: int) -> bool:
    title(f"Phase {phase} tests")
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", *TESTS[phase]], cwd=ROOT)
    return proc.returncode == 0


# --- demos ----------------------------------------------------------------------


def demo_0() -> None:
    import vericlaim
    from reportlab.graphics import renderPM
    from svglib.svglib import svg2rlg

    title("Phase 0 demo: setup")
    print(f"python {sys.version.split()[0]}, vericlaim {vericlaim.__version__}")
    img = renderPM.drawToPIL(svg2rlg(str(ROOT / "data/sample-claim/damage-left-side.svg")))
    print(f"SVG rasterizer works: damage-left-side.svg -> {img.size[0]}x{img.size[1]} px")


def demo_1() -> None:
    from pydantic import ValidationError

    from vericlaim.schemas import EvidenceStore
    from vericlaim.zones import best_relation, parse_zones

    title("Phase 1 demo: schemas and zones")
    data = json.loads((ROOT / "data/sample-claim/expected-evidence-store.json").read_text(encoding="utf-8"))
    store = EvidenceStore.model_validate(data)
    print(f"Organizers' sample store loads: {store.claim_id}, {len(store.evidences)} evidences")
    for ev in store.evidences:
        print(f"  {ev.evidence_id:<30} {ev.source_type:<8} conf={ev.confidence}")
    data["evidences"][0]["evidence_id"] = "Bad Id"
    try:
        EvidenceStore.model_validate(data)
        print("!! a bad evidence id was accepted")
    except ValidationError:
        print("A bad evidence id ('Bad Id') is rejected: OK")
    estimate = parse_zones("aile avant gauche et portiere avant gauche")
    print(f"Zones: 'aile avant gauche et portiere avant gauche' -> {estimate}")
    for other in (["front_left_door"], ["front_bumper"], ["rear"]):
        print(f"  vs {other[0]:<16} -> {best_relation(estimate, other)}")


def _print_claim(result) -> None:
    c = result.claim
    if c is None:
        print(f"  (no claim) errors: {[e.message for e in result.errors]}")
        return
    policy = f"{c.policy.policy_id} deductible={c.policy.deductible_eur}" if c.policy else "NONE"
    print(f"  {c.claim_id}: {c.incident.date} {c.incident.type or '-'} declared={c.declared_amount_eur} policy={policy}")
    for a in c.attachments:
        print(f"      {a.ref:<45} kind={a.kind} exists={a.exists}")
    for e in result.errors:
        print(f"      ERROR {e.state}: {e.message}")


def demo_2() -> None:
    import tempfile

    from vericlaim.ingest import load_claim, load_claims, parse_claim

    title("Phase 2 demo: ingestion")
    print("Sample claim (data/sample-claim):")
    _print_claim(load_claim(ROOT / "data/sample-claim"))
    print("Synthetic claims (data/synthetic-dataset):")
    for result in load_claims(ROOT / "data/synthetic-dataset"):
        _print_claim(result)
    print("A broken claim: missing file, unsupported type, unknown policy, bad date (must not crash):")
    broken = {
        "claim_id": "CLM-BROKEN",
        "policy_id": "POL-NOPE",
        "incident": {"date": "17/11/2026", "type": "collision", "description": "x"},
        "attachments": ["missing.pdf", "voice.mp3"],
    }
    with tempfile.TemporaryDirectory() as tmp:
        _print_claim(parse_claim(broken, tmp, "broken.json", policies={}))


def demo_3() -> None:
    from collections import Counter

    from eval.generate_cases import MANIFEST, manifest

    title("Phase 3 demo: eval sets")
    for split in ("dev", "heldout"):
        labels = json.loads((ROOT / f"eval/{split}/expected-results.json").read_text(encoding="utf-8"))
        routes = Counter(l["route"] for l in labels)
        risks = Counter(l["fraud_risk"] for l in labels)
        print(f"{split:<8} {len(labels)} cases  routes={dict(routes)}  fraud_risk={dict(risks)}")
    frozen = (ROOT / "eval/heldout" / MANIFEST).read_text(encoding="utf-8") == manifest(ROOT / "eval/heldout")
    print(f"Held-out set unchanged since freeze: {'OK' if frozen else '!! MODIFIED'}")
    meta = json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))
    print("Look at one dev case yourself:")
    case = next(m for m in meta if m["template"] == "zone_mismatch")
    print(f"  {case['claim_id']} ({case['template']}): {case['notes']}")
    print(f"  files: eval/dev/cases/{case['claim_id'][4:]}/  (open the .svg in a browser)")


def _show_store(store) -> None:
    for ev in store.evidences:
        print(f"  {ev.evidence_id:<28} {ev.source_type:<8} conf={ev.confidence:<4} {ev.attributes}")
    for err in store.error_states:
        print(f"  ERROR {err.state} ({err.stage}): {err.message}")


def demo_4() -> None:
    from vericlaim.agents import doc_agent, form_agent, image_agent, policy_agent
    from vericlaim.ingest import load_claims

    title("Phase 4 demo: form, policy, document and image agents")
    for result in load_claims(ROOT / "data/synthetic-dataset"):
        store = result.new_store()
        for agent in (form_agent, policy_agent, doc_agent, image_agent):
            agent.run(result.claim, store)
        print(f"{result.claim.claim_id}:")
        _show_store(store)

    print("Degraded inputs (dev set): unreadable estimate, then malformed agent output twice:")
    meta = json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))
    by_template = {m["template"]: m["claim_id"] for m in meta}
    results = {r.claim.claim_id: r for r in load_claims(ROOT / "eval/dev")}
    for template, extractor in [("unreadable_estimate", doc_agent.regex_extract),
                                ("malformed_doc_output", lambda text, attempt: {"amount_eur": "garbage"})]:
        result = results[by_template[template]]
        store = result.new_store()
        res = doc_agent.run(result.claim, store, extractor=extractor)
        print(f"{result.claim.claim_id} ({template}): rejected={res.rejected_outputs} "
              f"regenerations={res.regenerations} failed={res.failed}")
        _show_store(store)


def demo_5() -> None:
    from vericlaim.agents import contract_rag, form_agent, policy_agent
    from vericlaim.agents.contract_rag import load_contract
    from vericlaim.ingest import load_claims

    title("Phase 5 demo: contract RAG with citations")
    contract = load_contract()
    print(f"Contract {contract.ref}: {len(contract.clauses)} clauses")
    for c in contract.clauses:
        print(f"  {c.clause_id} {c.title:<22} polarity={c.polarity}")
    hit = contract.search("collision excluded", "excludes")
    print(f"Negation trap: BM25 for 'collision excluded' ranks {hit.clause.clause_id} first "
          f"(score {hit.score:.2f}), but its excluded subject is {hit.clause.excluded_subject()}")
    for result in load_claims(ROOT / "data/synthetic-dataset"):
        store = result.new_store()
        for agent in (form_agent, policy_agent, contract_rag):
            agent.run(result.claim, store)
        cov = store.get("ev-contract-coverage-check").attributes
        period = store.get("ev-contract-period-check").attributes
        retrieved = {e.attributes["clause_id"]: sorted(e.attributes["topics"])
                     for e in store.evidences if "topics" in e.attributes}
        print(f"{result.claim.claim_id}: coverage={cov['status']} ({cov['clause_id']}), "
              f"period={period['status']}")
        print(f"    retrieved: {retrieved}")
        print(f"    reason: {cov['reason']}")


def demo_7() -> None:
    from vericlaim import consistency, fraud
    from vericlaim.agents import contract_rag, doc_agent, form_agent, image_agent, policy_agent
    from vericlaim.ingest import load_claims

    title("Phase 7 demo: fraud score and consistency auditor")
    print(f"High risk at score >= {fraud.HIGH_THRESHOLD}; weights: material 0.5, weak 0.2, very weak 0.1")
    for result in load_claims(ROOT / "data/synthetic-dataset"):
        store = result.new_store()
        for agent in (form_agent, policy_agent, doc_agent, image_agent, contract_rag, consistency, fraud):
            agent.run(result.claim, store)
        print(f"{result.claim.claim_id}: fraud score={store.fraud.score} risk={store.fraud.risk}  "
              f"consistency={store.consistency.status}")
        for s in store.fraud.signal_details:
            print(f"    signal {s.id:<26} +{s.weight}  {s.evidence_ids}")
        for issue in store.consistency.issues:
            print(f"    issue  {issue}")


def demo_8() -> None:
    from tests.pipeline import build_store
    from vericlaim.arbiter import arbitrate
    from vericlaim.citations import decide
    from vericlaim.ingest import load_claim, load_claims

    title("Phase 8 demo: blind arbiter + citation validator")
    expected = {e["claim_id"]: e for e in json.loads(
        (ROOT / "data/synthetic-dataset/expected-results.json").read_text(encoding="utf-8"))}
    for result in load_claims(ROOT / "data/synthetic-dataset"):
        decision, report = decide(build_store(result))
        e = expected[decision.claim_id]
        ok = (decision.decision == e["coverage_decision"] and decision.route == e["route"]
              and decision.fraud_risk == e["fraud_risk"] and set(e["required_citations"]) <= set(decision.citations))
        print(f"{decision.claim_id}: rule {decision.rule} -> {decision.decision} / {decision.route} / "
              f"fraud_risk={decision.fraud_risk} amount={decision.eligible_amount_eur} "
              f"confidence={decision.confidence}  {'OK vs expected' if ok else '!! DIFFERS from expected'}")
        print(f"    citations: {decision.citations}")
        print(f"    {decision.explanation}")
    sample = arbitrate(build_store(load_claim(ROOT / "data/sample-claim")))
    print(f"Sample claim: rule {sample.rule} -> {sample.route}: {sample.explanation}")

    print("Invented citation, twice (validator rejects, regenerates once, then escalates):")
    store = build_store(next(r for r in load_claims(ROOT / "data/synthetic-dataset")
                             if r.claim.claim_id == "CLM-SYN-001"))
    liar = lambda s, attempt: arbitrate(s).model_copy(update={"citations": ["C-01", "ev-invented"]})
    decision, report = decide(store, liar)
    print(f"    rejected={report.rejected_outputs} regenerations={report.regenerations} -> {decision.route}, "
          f"errors={[str(x) for x in decision.error_states]}")


def demo_9() -> None:
    import tempfile

    from vericlaim import orchestrator
    from vericlaim.cli import main

    print("One run, step by step (CLM-SYN-001):")
    r = next(r for r in orchestrator.run_path("data/synthetic-dataset") if r.claim_id == "CLM-SYN-001")
    for s in r.steps:
        extra = f" attempts={s.attempts}" if s.attempts > 1 else ""
        print(f"  {s.step:<14} {s.status:<8} {s.seconds * 1000:6.1f} ms{extra}")
    print("Its draft letter:")
    print("  " + r.letter.replace("\n", "\n  "))
    print("run-synthetic (4 required cases + perturbations), into a temporary folder:")
    with tempfile.TemporaryDirectory() as out:
        code = main(["run-synthetic", "--out", out])
    print(f"exit code {code} (non-zero means a mismatch). "
          "Run `python -m vericlaim run-synthetic` to write results/ for real.")


def demo_10() -> None:
    import tempfile

    from eval.run_eval import main

    print("Evaluation on the dev set (the held-out run writes results/metrics.md):")
    with tempfile.TemporaryDirectory() as out:
        code = main(["--split", "dev", "--no-perturbations", "--out", out])
    print(f"exit code {code} (non-zero means an invalid citation, a crashed step or a failed scenario). "
          "Run `python -m eval.run_eval` for the held-out + dev metrics.")


def demo_11() -> None:
    from vericlaim.cli import main

    print("The suspect demo case, as shown live (the other two: --case normal, --case missing-file):")
    main(["demo", "--case", "suspect", "--no-color"])
    print("Full walk-through: `python -m vericlaim demo --pause`; script: docs/demo-script.md")


def demo_12() -> None:
    from eval.probes import main

    print("Boundary probes on CLM-SYN-001 (the report's examples section):")
    main()
    print("Rebuild the PDF report: `python docs/report/build.py` (needs XeLaTeX; --tex-only for the tables).")


DEMOS = {0: demo_0, 1: demo_1, 2: demo_2, 3: demo_3, 4: demo_4, 5: demo_5, 7: demo_7, 8: demo_8, 9: demo_9,
         10: demo_10, 11: demo_11, 12: demo_12}


def check_environment() -> bool:
    """Stop early, with a clear message, when run outside the project's venv."""
    import importlib.util

    needed = ["pytest", "pydantic", "pypdf", "svglib", "reportlab", "jsonschema", "numpy"]
    missing = [name for name in needed if importlib.util.find_spec(name) is None]
    if not missing:
        return True
    print(f"This Python ({sys.executable}) is missing: {', '.join(missing)}.")
    print("Run the script with the project's venv Python. On Windows use `python`, not `python3`:")
    print("    .venv\\Scripts\\activate")
    print("    python scripts/check_phase.py all")
    print("Or install the dependencies: pip install -r requirements.txt")
    return False


def main(argv: list[str]) -> int:
    if not check_environment():
        return 2
    if len(argv) != 1 or (argv[0] != "all" and not (argv[0].isdigit() and int(argv[0]) in TESTS)):
        print(__doc__)
        print(f"Phases available: {sorted(TESTS)}")
        return 2
    phases = sorted(TESTS) if argv[0] == "all" else [int(argv[0])]
    ok = True
    for phase in phases:
        ok = run_tests(phase) and ok
        DEMOS[phase]()
    title("RESULT: " + ("all tests passed" if ok else "SOME TESTS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
