import datetime as dt
import json
from pathlib import Path

import jsonschema
import pytest

from vericlaim import consistency, fraud
from vericlaim.agents import contract_rag, doc_agent, form_agent, image_agent, policy_agent
from vericlaim.comparisons import compare
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import ConsistencyStatus, Evidence, EvidenceStore, FraudRisk, SourceType

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8"))
AGENTS = (form_agent, policy_agent, doc_agent, image_agent, contract_rag)


def pipeline(result, doc_extractor=None):
    store = result.new_store()
    for agent in AGENTS:
        if agent is doc_agent and doc_extractor:
            agent.run(result.claim, store, extractor=doc_extractor)
        else:
            agent.run(result.claim, store)
    consistency.run(None, store)  # both stages read only the store
    fraud.run(None, store)
    return store


def synthetic(claim_id):
    return next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == claim_id)


def signal_ids(store):
    return [s.id for s in store.fraud.signal_details]


# --- the four required cases ------------------------------------------------------------


def test_syn_001_clean():
    store = pipeline(synthetic("CLM-SYN-001"))
    assert (store.fraud.risk, store.fraud.score, store.fraud.signals) == (FraudRisk.LOW, 0.0, [])
    assert store.consistency.status is ConsistencyStatus.CONSISTENT


def test_syn_002_missing_estimate_is_unknown_not_high():
    store = pipeline(synthetic("CLM-SYN-002"))
    assert store.fraud.risk is FraudRisk.UNKNOWN  # the undamaged front photo must not make it "high"
    assert signal_ids(store) == ["damage_not_visible"]
    assert store.consistency.status is ConsistencyStatus.AMBIGUOUS
    assert any("Key evidence missing (repair estimate amount)" in i for i in store.consistency.issues)


def test_syn_003_contradictions():
    store = pipeline(synthetic("CLM-SYN-003"))
    assert store.fraud.risk is FraudRisk.HIGH and store.fraud.score == 1.0
    assert signal_ids(store) == ["amount_overclaim", "estimate_before_incident", "severity_overstated",
                                 "hedged_wording"]
    assert store.consistency.status is ConsistencyStatus.INCONSISTENT
    assert len(store.consistency.issues) == 3  # wording is a signal, not a contradiction


def test_syn_004_excluded_gets_no_fraud_assessment_but_keeps_the_contradictions():
    store = pipeline(synthetic("CLM-SYN-004"))
    assert (store.fraud.risk, store.fraud.score, store.fraud.signals) == (FraudRisk.LOW, 0.0, [])
    assert store.consistency.status is ConsistencyStatus.INCONSISTENT
    assert "No fraud assessment" in store.consistency.issues[-1]
    assert store.consistency.issue_details[-1].evidence_ids == ["ev-contract-coverage-check"]


def test_not_in_policy_is_out_of_scope_like_excluded():
    """Rule 1 covers both 'excluded' and 'not in policy coverage': no payout, so no fraud assessment."""
    result = synthetic("CLM-SYN-001")
    result.claim.policy.coverage = ["third_party_liability"]
    result.claim.declared_amount_eur = 5550  # 3x the 1850 EUR estimate
    store = pipeline(result)
    assert store.get("ev-contract-coverage-check").attributes["status"] == "not_in_policy"
    assert store.fraud.risk is FraudRisk.LOW and store.fraud.score == 0
    assert store.consistency.status is ConsistencyStatus.INCONSISTENT  # contradictions still listed
    assert "not covered by this policy" in store.consistency.issues[-1]


def test_empty_store_is_ambiguous_not_consistent():
    """An unreadable claim leaves nothing to anchor an issue to: still not 'consistent'."""
    store = EvidenceStore(claim_id="CLM-EMPTY")
    fraud.run(None, store)
    consistency.run(None, store)
    assert store.consistency.status is ConsistencyStatus.AMBIGUOUS
    assert store.fraud.risk is FraudRisk.UNKNOWN


def test_sample_claim_is_consistent():
    store = pipeline(load_claim(ROOT / "data/sample-claim"))
    assert store.fraud.risk is FraudRisk.LOW
    assert store.consistency.status is ConsistencyStatus.CONSISTENT


# --- perturbations ------------------------------------------------------------------------


def test_perturbed_incident_date_turns_a_clean_claim_into_a_fraud_review():
    """SYN-001 with the incident moved after the estimate date (2026-11-18)."""
    result = synthetic("CLM-SYN-001")
    result.claim.incident.date = dt.date(2026, 11, 25)
    store = pipeline(result)
    assert signal_ids(store) == ["estimate_before_incident"]
    assert store.fraud.risk is FraudRisk.HIGH
    assert store.consistency.status is ConsistencyStatus.INCONSISTENT


def test_small_rounding_difference_is_not_a_signal():
    result = synthetic("CLM-SYN-001")
    result.claim.declared_amount_eur = 1990  # estimate 1850: +7.6%
    assert pipeline(result).fraud.signals == []


def test_declaring_less_than_the_estimate_is_odd_but_not_suspicious():
    result = synthetic("CLM-SYN-001")
    result.claim.declared_amount_eur = 800  # estimate 1850
    store = pipeline(result)
    assert store.fraud.signals == [] and store.fraud.risk is FraudRisk.LOW
    assert store.consistency.status is ConsistencyStatus.AMBIGUOUS


def test_store_with_fraud_and_consistency_is_valid():
    store = pipeline(synthetic("CLM-SYN-003"))
    EvidenceStore.model_validate(store.model_dump())  # every cited evidence id exists
    jsonschema.validate(store.to_contract_dict(), SCHEMA)  # starter contract still satisfied
    assert store.is_complete()


def test_signal_reasons_never_accuse():
    store = pipeline(synthetic("CLM-SYN-003"))
    assert all("fraud" not in s.lower() for s in store.fraud.signals)


# --- the score on hand-built stores --------------------------------------------------------


def _ev(evidence_id, source, **attributes):
    return Evidence(evidence_id=evidence_id, source_type=source, claim="test", confidence=1.0, attributes=attributes)


def _store(declared=1000, estimate=1000, incident="2026-11-10", estimate_date="2026-11-12",
           policy_start="2026-01-01", declared_severity=None, hedged=False, photo_severity="moderate"):
    evs = [
        _ev("ev-policy-coverage", SourceType.CONTRACT, coverage=["collision_damage"]),
        _ev("ev-policy-period", SourceType.CONTRACT, effective_from=policy_start, effective_to="2026-12-31"),
        _ev("ev-form-incident-date", SourceType.FORM, incident_date=incident),
        _ev("ev-form-declared-amount", SourceType.FORM, amount_eur=declared),
        _ev("ev-form-declared-damage", SourceType.FORM, zones=["front_left_door"], severity=declared_severity,
            hedged=hedged, hedge_words=["alleged"] if hedged else []),
        _ev("ev-pdf-estimate-amount", SourceType.PDF, amount_eur=estimate),
        _ev("ev-pdf-estimate-date", SourceType.PDF, estimate_date=estimate_date),
        _ev("ev-image-photo", SourceType.IMAGE, damage_found=True, zones=["front_left_door"],
            severity=photo_severity),
    ]
    return EvidenceStore(claim_id="CLM-T", evidences=evs)


def test_one_weak_signal_stays_low():
    assert fraud.assess(_store(declared=1300)).risk is FraudRisk.LOW  # amount_gap 0.2


def test_weak_signals_can_add_up_to_high():
    store = _store(declared=1300, declared_severity="major", hedged=True)  # 0.2 + 0.2 + 0.1
    assessment = fraud.assess(store)
    assert assessment.score == 0.5 and assessment.risk is FraudRisk.HIGH
    assert consistency.audit(store).status is ConsistencyStatus.AMBIGUOUS  # still no material contradiction


def test_recent_policy_is_a_signal_but_not_a_contradiction():
    store = _store(policy_start="2026-11-01")
    assert [s.id for s in fraud.assess(store).signal_details] == ["recent_policy"]
    assert consistency.audit(store).status is ConsistencyStatus.CONSISTENT


def test_understated_severity_is_not_a_fraud_signal():
    findings = compare(_store(declared_severity="minor", photo_severity="major"))
    assert [(f.id, f.fraud_weight, f.consistency) for f in findings] == [("severity_understated", 0.0, "ambiguous")]


def test_score_is_capped_at_one():
    store = _store(declared=5000, estimate_date="2026-11-01", declared_severity="major", hedged=True,
                   policy_start="2026-11-01")
    assert fraud.assess(store).score == 1.0


# --- dev set: risk matches the labels, consistency matches the route ----------------------


def _dev_cases():
    meta = {m["claim_id"]: m for m in json.loads((ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))}
    labels = {e["claim_id"]: e for e in json.loads(
        (ROOT / "eval/dev/expected-results.json").read_text(encoding="utf-8"))}
    return [(r, meta[r.claim_id], labels[r.claim_id]) for r in load_claims(ROOT / "eval/dev")]


@pytest.mark.parametrize("result, meta, label", _dev_cases(), ids=lambda x: getattr(x, "claim_id", ""))
def test_dev_set(result, meta, label):
    malformed = (meta["perturbation"] or {}).get("agent") == "doc_agent"
    store = pipeline(result, doc_extractor=(lambda text, attempt: {"amount_eur": "garbage"}) if malformed else None)
    assert store.fraud.risk.value == label["fraud_risk"]
    status = store.consistency.status
    if label["route"] == "fraud_review":
        assert status is ConsistencyStatus.INCONSISTENT
    if label["route"] == "automatic" and label["coverage_decision"] == "covered":
        assert status is ConsistencyStatus.CONSISTENT
    if meta["template"] == "severity_mismatch_only":
        assert status is ConsistencyStatus.AMBIGUOUS
