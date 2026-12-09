import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from vericlaim.schemas import CoverageDecision, Decision, FraudRisk, Route

ROOT = Path(__file__).resolve().parents[1]

EXAMPLE = {
    "claim_id": "CLM-SYN-001",
    "decision": "covered",
    "route": "automatic",
    "needs_human_review": False,
    "fraud_score": 0.12,
    "fraud_risk": "low",
    "fraud_signals": [],
    "eligible_amount_eur": 1550,
    "citations": ["ev-form-incident-date", "ev-pdf-estimate-amount", "C-01", "C-05"],
    "confidence": 0.91,
    "explanation": "Collision covered. Eligible amount = estimate 1850 EUR - deductible 300 EUR.",
}


def test_results_expectations_example_validates():
    d = Decision(**EXAMPLE)
    assert d.decision is CoverageDecision.COVERED
    assert d.coverage_decision is CoverageDecision.COVERED
    assert d.clause_citations() == ["C-01", "C-05"]
    assert d.evidence_citations() == ["ev-form-incident-date", "ev-pdf-estimate-amount"]


def test_decision_values_match_expected_results_vocabulary():
    expected = json.loads((ROOT / "data/synthetic-dataset/expected-results.json").read_text())
    for case in expected:
        CoverageDecision(case["coverage_decision"])
        Route(case["route"])
        FraudRisk(case["fraud_risk"])


@pytest.mark.parametrize(
    "change",
    [
        {"needs_human_review": True},  # automatic route but flagged for review
        {"route": "fraud_review"},  # review route but not flagged
        {"eligible_amount_eur": None},  # covered without an amount
        {"decision": "not_covered", "eligible_amount_eur": 1550},  # payout on a refusal
        {"citations": []},  # every decision must cite something
        {"citations": ["C-1"]},
        {"citations": ["evidence-1"]},
        {"fraud_score": 1.2},
        {"route": "auto"},
        {"error_states": ["boom"]},
    ],
)
def test_incoherent_decision_rejected(change):
    with pytest.raises(ValidationError):
        Decision(**{**EXAMPLE, **change})


def test_fraud_review_decision():
    d = Decision(
        **{
            **EXAMPLE,
            "decision": "undetermined",
            "route": "fraud_review",
            "needs_human_review": True,
            "fraud_risk": "high",
            "eligible_amount_eur": None,
            "citations": ["C-01", "C-04"],
        }
    )
    assert d.route is Route.FRAUD_REVIEW
