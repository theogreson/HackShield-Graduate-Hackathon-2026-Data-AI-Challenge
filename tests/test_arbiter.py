"""Blind arbiter: the rule table on the required cases, the dev set and edge cases."""

import json
import re
from pathlib import Path

import pytest

from tests.pipeline import build_store
from vericlaim.arbiter import CONFIDENCE_THRESHOLD, arbitrate
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import (
    ConsistencyAssessment,
    ConsistencyStatus,
    CoverageDecision,
    ErrorState,
    EvidenceStore,
    FraudAssessment,
    FraudRisk,
    Route,
)

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def synthetic():
    return {r.claim.claim_id: r for r in load_claims(ROOT / "data/synthetic-dataset")}


@pytest.mark.parametrize("expected", read("data/synthetic-dataset/expected-results.json"),
                         ids=lambda e: e["claim_id"])
def test_required_cases_match_expected_results(expected):
    d = arbitrate(build_store(synthetic()[expected["claim_id"]]))
    assert d.coverage_decision == expected["coverage_decision"]
    assert d.route == expected["route"]
    assert d.fraud_risk == expected["fraud_risk"]
    assert set(expected["required_citations"]) <= set(d.citations)


def test_syn001_amount_and_example_shape():
    d = arbitrate(build_store(synthetic()["CLM-SYN-001"]))
    assert d.eligible_amount_eur == 1550  # 1850 estimate - 300 deductible (C-05)
    assert d.rule == 6 and not d.needs_human_review and d.confidence >= CONFIDENCE_THRESHOLD
    assert {"ev-form-incident-date", "ev-pdf-estimate-amount", "C-01", "C-05"} <= set(d.citations)


def test_dev_set_matches_labels():
    labels = {l["claim_id"]: l for l in read("eval/dev/expected-results.json")}
    meta = {m["claim_id"]: m for m in read("eval/dev/cases-meta.json")}
    rules = set()
    for result in load_claims(ROOT / "eval/dev"):
        d = arbitrate(build_store(result, meta[result.claim.claim_id]["perturbation"]))
        label = labels[d.claim_id]
        assert (d.decision, d.route, d.fraud_risk, d.eligible_amount_eur, d.rule) == (
            label["coverage_decision"], label["route"], label["fraud_risk"], label["eligible_amount_eur"],
            label["rule"]), (meta[d.claim_id]["template"], d.explanation)
        assert set(label["required_citations"]) <= set(d.citations)
        rules.add(d.rule)
    assert rules == set(range(7))  # every rule is exercised


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"])
def test_every_citation_exists_and_confidence_is_min_of_cited(claim_id):
    store = build_store(synthetic()[claim_id])
    d = arbitrate(store)
    ev = [c for c in d.citations if c.startswith("ev-")]
    assert ev and all(store.has(c) for c in ev)
    assert all(re.fullmatch(r"C-\d{2}", c) for c in d.citations if not c.startswith("ev-"))
    if d.rule != 6:
        assert d.confidence == min(store.get(c).confidence for c in ev)


def test_explanations_never_accuse():
    for result in synthetic().values():
        text = arbitrate(build_store(result)).explanation.lower()
        assert "fraudulent" not in text and "fraudster" not in text


def test_fraud_review_says_signal_is_not_proof():
    d = arbitrate(build_store(synthetic()["CLM-SYN-003"]))
    assert "not proof" in d.explanation and d.error_states == [ErrorState.NEEDS_HUMAN_REVIEW]


# --- rule 0 and degraded stores ----------------------------------------------------


def test_empty_store_does_not_crash_and_cites_c03():
    d = arbitrate(EvidenceStore(claim_id="CLM-EMPTY"))
    assert (d.rule, d.decision, d.route, d.fraud_risk) == (0, "undetermined", "human_review", "unknown")
    assert d.citations == ["C-03"] and d.confidence == 0


def test_unreadable_claim_goes_to_rule0(tmp_path):
    (tmp_path / "claim.json").write_text("{broken", encoding="utf-8")
    result = load_claim(tmp_path)
    store = build_store(result)
    store.fraud = FraudAssessment(score=0, risk=FraudRisk.UNKNOWN)
    store.consistency = ConsistencyAssessment(status=ConsistencyStatus.AMBIGUOUS)
    d = arbitrate(store)
    assert d.rule == 0 and d.claim_id == "UNKNOWN" and ErrorState.INVALID_INPUT in d.error_states


def test_unknown_policy_goes_to_rule0():
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy = None
    d = arbitrate(build_store(result))
    assert d.rule == 0 and "policy" in d.explanation


def test_pipeline_crash_goes_to_rule0():
    store = build_store(synthetic()["CLM-SYN-001"])
    store.add_error(ErrorState.EXTRACTION_FAILED, "orchestrator", "image_agent raised RuntimeError")
    assert arbitrate(store).rule == 0


def test_missing_fraud_assessment_goes_to_rule0():
    store = build_store(synthetic()["CLM-SYN-001"])
    store.fraud = None
    assert arbitrate(store).rule == 0


def test_sample_claim_unverifiable_period_goes_to_human_review():
    """The sample policy has no dates: C-01's period condition cannot be checked."""
    d = arbitrate(build_store(load_claim(ROOT / "data/sample-claim")))
    assert (d.rule, d.route, d.decision) == (5, "human_review", "undetermined")
    assert "ev-contract-period-check" in d.citations and d.confidence < CONFIDENCE_THRESHOLD


def test_missing_deductible_goes_to_human_review():
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy.deductible_eur = None
    d = arbitrate(build_store(result))
    assert d.rule == 5 and "deductible" in d.explanation


def test_deductible_above_estimate_floors_at_zero():
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy.deductible_eur = 5000
    d = arbitrate(build_store(result))
    assert d.rule == 6 and d.eligible_amount_eur == 0


def test_not_in_policy_cites_the_coverage_checks_clause():
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy.coverage = ["third_party_liability"]
    store = build_store(result)
    d = arbitrate(store)
    assert (d.rule, d.decision, d.fraud_risk) == (1, CoverageDecision.NOT_COVERED, FraudRisk.LOW)
    assert store.get("ev-contract-coverage-check").attributes["clause_id"] in d.citations
    assert "not covered by this policy" in d.explanation


def test_route_flags():
    for result in synthetic().values():
        d = arbitrate(build_store(result))
        assert d.needs_human_review == (d.route is not Route.AUTOMATIC)


# --- review fixes (PR #14 findings)


def dev_case(template):
    meta = next(m for m in read("eval/dev/cases-meta.json") if m["template"] == template)
    result = next(r for r in load_claims(ROOT / "eval/dev") if r.claim and r.claim.claim_id == meta["claim_id"])
    return build_store(result, meta["perturbation"])


def test_rule2_with_high_risk_cites_the_signal_evidence():
    store = dev_case("outside_period_with_fraud_signal")
    d = arbitrate(store)
    assert d.rule == 2 and d.fraud_risk == "high"
    signal_ids = {i for s in store.fraud.signal_details for i in s.evidence_ids}
    assert signal_ids and signal_ids <= set(d.citations)
    basis = [c for c in ("ev-contract-period-check", "ev-form-incident-date", "ev-policy-period") if store.has(c)]
    assert d.confidence == min(store.get(c).confidence for c in basis)  # signals are for the record only


def test_rule2_with_low_risk_cites_no_signals():
    d = arbitrate(dev_case("outside_policy_period"))
    assert d.rule == 2 and d.fraud_risk != "high"
    assert len([c for c in d.citations if c.startswith("ev-")]) <= 3


def test_rule0_confidence_is_zero_like_the_validator_fallback():
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy = None
    d = arbitrate(build_store(result))
    assert d.rule == 0 and d.confidence == 0.0
    assert arbitrate(EvidenceStore(claim_id="CLM-EMPTY")).confidence == 0.0


def test_rule5_keeps_the_confidence_it_computed():
    """The always-cited incident date (confidence 1.0) must not mask the candidate confidence."""
    covered = arbitrate(build_store(synthetic()["CLM-SYN-001"]))
    result = synthetic()["CLM-SYN-001"]
    result.claim.policy.deductible_eur = None
    d = arbitrate(build_store(result))
    assert d.rule == 5 and d.confidence < 1.0 and d.confidence <= covered.confidence


def test_explanations_have_no_double_full_stop():
    labels = read("eval/dev/cases-meta.json")
    for m in labels:
        result = next(r for r in load_claims(ROOT / "eval/dev") if r.claim and r.claim.claim_id == m["claim_id"])
        d = arbitrate(build_store(result, m["perturbation"]))
        assert ".." not in d.explanation, (m["template"], d.explanation)
    assert arbitrate(dev_case("severity_mismatch_only")).rule == 5


@pytest.mark.parametrize("field, value", [("estimated_amount_eur", -500), ("estimated_amount_eur", "lots"),
                                          ("description", "")], ids=["negative", "text", "empty-description"])
def test_an_invalid_form_field_blocks_the_automatic_payout(tmp_path, field, value):
    """Found by the jury-style check: an invalid declared amount was dropped at ingestion, so the
    over-claim comparison could not run, and CLM-SYN-001 was still paid automatically (rule 6)."""
    import shutil

    shutil.copytree(ROOT / "data", tmp_path / "data")
    path = tmp_path / "data/synthetic-dataset/claims.json"
    claims = json.loads(path.read_text(encoding="utf-8"))
    target = claims[0]["incident"] if field == "description" else claims[0]
    target[field] = value
    path.write_text(json.dumps(claims), encoding="utf-8")
    result = next(r for r in load_claims(path.parent) if r.claim.claim_id == "CLM-SYN-001")
    decision = arbitrate(build_store(result))
    assert (decision.rule, decision.route.value, decision.eligible_amount_eur) == (5, "human_review", None)
    assert "invalid fields" in decision.explanation
