"""Decision letter: one per route, cites only the decision's citations, never accuses."""

from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.letter import DRAFT_NOTE, withheld_citations

ROOT = Path(__file__).resolve().parents[1]
RESULTS = {r.claim_id: r for r in orchestrator.run_path(ROOT / "data/synthetic-dataset")}


@pytest.mark.parametrize("claim_id", list(RESULTS))
def test_letter_references_are_exactly_the_citations(claim_id):
    result = RESULTS[claim_id]
    letter = result.letter
    assert letter.startswith(DRAFT_NOTE) and claim_id in letter
    refs = letter.split("References (for the claims handler):")[1]
    cited = [line.strip()[2:].split(" ")[0] for line in refs.strip().splitlines()]
    assert sorted(cited + withheld_citations(result.decision)) == sorted(result.decision.citations)


def test_covered_letter_states_amount():
    assert "eligible amount is 1550 EUR" in RESULTS["CLM-SYN-001"].letter


def test_missing_evidence_letter_asks_for_the_estimate():
    assert "please send us: repair estimate amount" in RESULTS["CLM-SYN-002"].letter


def test_fraud_review_letter_does_not_accuse():
    result = RESULTS["CLM-SYN-003"]
    letter = result.letter.lower()  # the whole letter, references included
    assert "fraud" not in letter and "suspic" not in letter and "c-04" not in letter
    assert "additional checks" in letter
    assert "C-04" in result.decision.citations and withheld_citations(result.decision) == ["C-04"]
    assert result.to_dict()["letter_withheld_citations"] == ["C-04"]  # kept for the handler


def test_not_covered_letter_names_the_exclusion():
    letter = RESULTS["CLM-SYN-004"].letter
    assert "not covered by your policy" in letter and "C-02" in letter
    assert "Exclusion" in letter or "Mechanical failure" in letter  # clause title from the RAG
