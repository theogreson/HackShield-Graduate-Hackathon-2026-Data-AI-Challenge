"""Decision letter: one per route, cites only the decision's citations, never accuses."""

from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.ingest import load_claims
from vericlaim.letter import DRAFT_NOTE

ROOT = Path(__file__).resolve().parents[1]
RESULTS = {r.claim_id: r for r in orchestrator.run_path(ROOT / "data/synthetic-dataset")}


@pytest.mark.parametrize("claim_id", list(RESULTS))
def test_letter_references_are_exactly_the_citations(claim_id):
    result = RESULTS[claim_id]
    letter = result.letter
    assert letter.startswith(DRAFT_NOTE) and claim_id in letter
    refs = letter.split("References (for the claims handler):")[1]
    cited = [line.strip()[2:].split(" ")[0] for line in refs.strip().splitlines()]
    assert sorted(cited) == sorted(result.decision.citations)


def test_covered_letter_states_amount():
    assert "eligible amount is 1550 EUR" in RESULTS["CLM-SYN-001"].letter


def test_missing_evidence_letter_asks_for_the_estimate():
    assert "please send us: repair estimate amount" in RESULTS["CLM-SYN-002"].letter


def test_fraud_review_letter_does_not_accuse():
    letter = RESULTS["CLM-SYN-003"].letter
    body = letter.split("References")[0].lower()
    assert "fraud" not in body and "suspic" not in body
    assert "additional checks" in body and "C-04" in letter


def test_not_covered_letter_names_the_exclusion():
    letter = RESULTS["CLM-SYN-004"].letter
    assert "not covered by your policy" in letter and "C-02" in letter
    assert "Exclusion" in letter or "Mechanical failure" in letter  # clause title from the RAG
