"""Citation validator: invented citations are rejected, logged, regenerated once, then escalated."""

import logging
from pathlib import Path

import pytest

from tests.pipeline import build_store
from vericlaim.arbiter import arbitrate
from vericlaim.citations import contract_clause_ids, decide, invalid_citations
from vericlaim.ingest import load_claims
from vericlaim.schemas import ErrorState, Route

ROOT = Path(__file__).resolve().parents[1]


def store_for(claim_id):
    result = next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == claim_id)
    return build_store(result)


def with_citation(decision, citation):
    return decision.model_copy(update={"citations": [*decision.citations, citation]})


def test_contract_clause_ids():
    assert contract_clause_ids() == {"C-01", "C-02", "C-03", "C-04", "C-05"}


def test_valid_decision_passes_first_time():
    store = store_for("CLM-SYN-001")
    decision, report = decide(store)
    assert decision == arbitrate(store)
    assert report.valid_first_time and report.regenerations == 0 and not report.fell_back


@pytest.mark.parametrize("invented", ["ev-invented-evidence", "C-09"])
def test_invented_citation_rejected_then_regenerated(invented, caplog):
    store = store_for("CLM-SYN-001")
    calls = []

    def flaky(s, attempt):
        calls.append(attempt)
        d = arbitrate(s)
        return with_citation(d, invented) if attempt == 1 else d

    with caplog.at_level(logging.WARNING, logger="vericlaim.citations"):
        decision, report = decide(store, flaky)
    assert calls == [1, 2]
    assert report.rejected_outputs == 1 and report.regenerations == 1 and not report.fell_back
    assert invented in report.rejections[0] and invented in caplog.text  # observable
    assert decision.route is Route.AUTOMATIC and invented not in decision.citations
    assert store.error_states == []  # recovered: nothing to escalate


def test_invented_citation_twice_goes_to_human_review():
    store = store_for("CLM-SYN-001")
    decision, report = decide(store, lambda s, attempt: with_citation(arbitrate(s), "ev-made-up"))
    assert report.rejected_outputs == 2 and report.regenerations == 1 and report.fell_back
    assert decision.route is Route.HUMAN_REVIEW and decision.decision == "undetermined"
    assert ErrorState.CITATION_INVALID in decision.error_states
    assert "ev-made-up" not in decision.citations and "C-03" in decision.citations
    assert all(store.has(c) for c in decision.citations if c.startswith("ev-"))
    assert store.error_states[-1].state is ErrorState.CITATION_INVALID
    assert store.error_states[-1].stage == "validator"


@pytest.mark.parametrize("bad_output", [
    lambda s, a: {"decision": "covered"},                     # not a Decision
    lambda s, a: arbitrate(s).model_copy(update={"claim_id": "CLM-OTHER"}),
    lambda s, a: (_ for _ in ()).throw(ValueError("garbled")),  # arbiter crashes
])
def test_malformed_output_twice_escalates(bad_output):
    store = store_for("CLM-SYN-003")
    decision, report = decide(store, bad_output)
    assert report.fell_back and decision.route is Route.HUMAN_REVIEW
    assert decision.fraud_risk == "high"  # the store's assessment is kept for the reviewer


def test_invalid_citations_helper():
    store = store_for("CLM-SYN-004")
    d = with_citation(with_citation(arbitrate(store), "C-07"), "ev-nope")
    assert invalid_citations(d, store, contract_clause_ids()) == ["C-07", "ev-nope"]


def test_every_required_case_validates():
    for claim_id in ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"):
        _, report = decide(store_for(claim_id))
        assert report.valid_first_time, claim_id
