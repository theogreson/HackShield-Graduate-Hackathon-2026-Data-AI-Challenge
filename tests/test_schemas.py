import pytest
from pydantic import ValidationError

from vericlaim.schemas import Evidence, EvidenceStore, SourceType


def make_ev(evidence_id="ev-form-incident-date", **kw):
    data = dict(
        evidence_id=evidence_id,
        source_type="form",
        source_ref="claim.json#/incident/date",
        claim="Incident date is 2026-11-17.",
        confidence=1,
        attributes={"incident_date": "2026-11-17"},
    )
    data.update(kw)
    return Evidence(**data)


def test_valid_evidence():
    ev = make_ev()
    assert ev.source_type is SourceType.FORM


@pytest.mark.parametrize("bad_id", ["form-date", "ev-Form", "ev_form", "ev-", "EV-form", "ev-form date"])
def test_bad_evidence_id_rejected(bad_id):
    with pytest.raises(ValidationError):
        make_ev(evidence_id=bad_id)


@pytest.mark.parametrize("conf", [-0.01, 1.01])
def test_confidence_out_of_range_rejected(conf):
    with pytest.raises(ValidationError):
        make_ev(confidence=conf)


def test_unknown_source_type_rejected():
    with pytest.raises(ValidationError):
        make_ev(source_type="policy")


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        make_ev(confidense=0.5)


def test_store_rejects_duplicate_ids():
    with pytest.raises(ValidationError):
        EvidenceStore(claim_id="CLM-1", evidences=[make_ev(), make_ev()])
    store = EvidenceStore(claim_id="CLM-1", evidences=[make_ev()])
    with pytest.raises(ValueError):
        store.add(make_ev())


def test_store_helpers():
    store = EvidenceStore(claim_id="CLM-1")
    store.add(make_ev())
    store.add(make_ev("ev-pdf-estimate-amount", source_type="pdf", attributes={"amount_eur": 1850}))
    assert store.has("ev-pdf-estimate-amount")
    assert store.get("ev-pdf-estimate-amount").attributes["amount_eur"] == 1850
    assert [e.evidence_id for e in store.by_source(SourceType.PDF)] == ["ev-pdf-estimate-amount"]
    assert not store.is_complete()
    with pytest.raises(KeyError):
        store.get("ev-missing")


def test_error_states_recorded_in_store():
    from vericlaim.schemas import ErrorState

    store = EvidenceStore(claim_id="CLM-1")
    store.add_error(ErrorState.INVALID_INPUT, "ingest", "attachment not found", "missing.svg")
    assert store.error_states[0].state is ErrorState.INVALID_INPUT
    assert store.to_contract_dict()["error_states"][0]["state"] == "invalid_input"
    with pytest.raises(ValidationError):
        store.add_error("crashed", "ingest", "x")


def _extended_store(**overrides):
    from vericlaim.schemas import (
        ConsistencyAssessment,
        ConsistencyIssue,
        ConsistencyStatus,
        FraudAssessment,
        FraudRisk,
        FraudSignal,
    )

    evs = [
        make_ev(),
        make_ev("ev-pdf-estimate-date", source_type="pdf", attributes={"estimate_date": "2026-11-18"}),
    ]
    sig = FraudSignal(
        id="estimate_before_incident",
        weight=0.4,
        reason="The repair estimate is dated before the declared incident.",
        evidence_ids=["ev-form-incident-date", "ev-pdf-estimate-date"],
    )
    issue = ConsistencyIssue(reason=sig.reason, evidence_ids=sig.evidence_ids)
    data = dict(
        claim_id="CLM-SYN-003",
        evidences=evs,
        fraud=FraudAssessment.from_signals(0.7, FraudRisk.HIGH, [sig]),
        consistency=ConsistencyAssessment.from_issues(ConsistencyStatus.INCONSISTENT, [issue]),
    )
    data.update(overrides)
    return EvidenceStore(**data)


def test_extended_fraud_and_consistency():
    store = _extended_store()
    assert store.is_complete()
    assert store.fraud.signals == [store.fraud.signal_details[0].reason]
    assert store.consistency.issues == [store.consistency.issue_details[0].reason]


def test_signal_citing_unknown_evidence_rejected():
    with pytest.raises(ValidationError, match="unknown evidence ids"):
        _extended_store(evidences=[make_ev()])  # ev-pdf-estimate-date is gone


def test_signal_needs_evidence_and_bounded_weight():
    from vericlaim.schemas import FraudSignal

    with pytest.raises(ValidationError):
        FraudSignal(id="x", weight=0.2, reason="r", evidence_ids=[])
    with pytest.raises(ValidationError):
        FraudSignal(id="x", weight=1.5, reason="r", evidence_ids=["ev-a"])
