import json
from pathlib import Path

import jsonschema
import pytest

from vericlaim.agents import contract_rag, form_agent, policy_agent
from vericlaim.agents.contract_rag import Clause, clause_for, load_contract, parse_contract
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import ErrorState, SourceType

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8"))


def build(result, **kwargs):
    store = result.new_store()
    for agent in (form_agent, policy_agent):
        agent.run(result.claim, store)
    contract_rag.run(result.claim, store, **kwargs)
    return store


def synthetic(claim_id):
    return next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == claim_id)


def check(store, name):
    return store.get(f"ev-contract-{name}-check").attributes


# --- contract parsing and retrieval -------------------------------------------------


def test_contract_is_split_into_five_clauses():
    contract = load_contract()
    assert [c.clause_id for c in contract.clauses] == ["C-01", "C-02", "C-03", "C-04", "C-05"]
    assert contract.get("C-02").title == "Mechanical failure"
    assert contract.ref == "data/synthetic-dataset/contracts/auto-policy-synthetic.md"


@pytest.mark.parametrize("clause_id, polarity", [
    ("C-01", "grants"), ("C-02", "excludes"), ("C-03", "requirement"), ("C-04", "requirement"), ("C-05", "rule")])
def test_clause_polarity(clause_id, polarity):
    assert load_contract().get(clause_id).polarity == polarity


@pytest.mark.parametrize("query, polarity, expected", [
    ("collision damage covered", "grants", "C-01"),
    ("mechanical failure excluded", "excludes", "C-02"),
    ("missing evidence description damage human review", None, "C-03"),
    ("material contradictions fraud review", None, "C-04"),
    ("deductible subtracted eligible repair amount", None, "C-05"),
])
def test_topic_queries_retrieve_the_right_clause(query, polarity, expected):
    assert load_contract().search(query, polarity).clause.clause_id == expected


def test_unrelated_query_finds_nothing():
    assert load_contract().search("roadside assistance towing abroad") is None


def test_excluded_subject_splits_off_the_negated_qualifier():
    head, qualifier = load_contract().get("C-02").excluded_subject()
    assert head == "Mechanical failure"
    assert qualifier == "an insured collision"


# --- the four required cases --------------------------------------------------------


@pytest.mark.parametrize("claim_id, status, clause_id", [
    ("CLM-SYN-001", "in_scope", "C-01"),
    ("CLM-SYN-002", "in_scope", "C-01"),
    ("CLM-SYN-003", "in_scope", "C-01"),
    ("CLM-SYN-004", "excluded", "C-02"),
])
def test_coverage_check_on_required_cases(claim_id, status, clause_id):
    store = build(synthetic(claim_id))
    assert check(store, "coverage")["status"] == status
    assert check(store, "coverage")["clause_id"] == clause_id
    assert check(store, "period")["status"] == "in_period"


@pytest.mark.parametrize("claim_id, required", [
    ("CLM-SYN-001", {"C-01", "C-05"}),
    ("CLM-SYN-002", {"C-03"}),
    ("CLM-SYN-003", {"C-01", "C-04"}),
    ("CLM-SYN-004", {"C-02"}),
])
def test_required_citations_are_available_in_the_store(claim_id, required):
    """Every clause expected-results.json requires is retrieved, so the arbiter can cite it."""
    store = build(synthetic(claim_id))
    retrieved = {e.attributes["clause_id"] for e in store.evidences if "topics" in e.attributes}
    assert required <= retrieved


def test_collision_is_not_excluded_by_the_negated_qualifier():
    """'collision' appears in C-02 only after 'without': a keyword match would wrongly exclude it."""
    store = build(synthetic("CLM-SYN-001"))
    exclusion = store.get("ev-contract-c-02").attributes["topics"]["exclusion"]
    assert exclusion["applies"] is False
    assert "negated qualifier" in exclusion["reason"]


def test_clause_for_topic():
    store = build(synthetic("CLM-SYN-003"))
    assert clause_for(store, "fraud_review") == "C-04"
    assert clause_for(store, "deductible") == "C-05"
    assert clause_for(store, "nonexistent") is None


def test_contract_evidence_shape_and_source_ref():
    store = build(synthetic("CLM-SYN-001"))
    ev = store.get("ev-contract-c-01")
    assert ev.source_type is SourceType.CONTRACT
    assert ev.source_ref == "data/synthetic-dataset/contracts/auto-policy-synthetic.md#C-01"
    assert "Collision damage is covered" in ev.attributes["text"]
    assert check(store, "coverage")["based_on"] == ["ev-form-incident-type", "ev-policy-coverage",
                                                     "ev-contract-c-02", "ev-contract-c-01"]


def test_store_still_matches_the_starter_contract():
    store = build(synthetic("CLM-SYN-004"))
    store.fraud = None  # filled in Phase 7; give the contract the minimum it requires
    data = store.to_contract_dict() | {"fraud": {"score": 0, "signals": []},
                                       "consistency": {"status": "consistent", "issues": []}}
    jsonschema.validate(data, SCHEMA)


# --- other situations ----------------------------------------------------------------


def test_sample_claim_inferred_type_and_no_policy_period():
    store = build(load_claim(ROOT / "data/sample-claim"))
    cov = check(store, "coverage")
    assert cov["status"] == "in_scope" and cov["incident_type_inferred"] is True
    assert store.get("ev-contract-coverage-check").confidence < 0.95  # inferred type: lower confidence
    assert check(store, "period")["status"] == "unknown"


def test_collision_on_a_liability_only_policy_is_not_in_policy():
    result = synthetic("CLM-SYN-001")
    result.claim.policy.coverage = ["third_party_liability"]
    cov = check(build(result), "coverage")
    assert cov["status"] == "not_in_policy" and cov["clause_id"] == "C-01"


def test_incident_outside_the_policy_period():
    result = synthetic("CLM-SYN-003")  # policy starts 2026-06-01
    result.claim.incident.date = result.claim.incident.date.replace(month=3)
    period = check(build(result), "period")
    assert period["status"] == "outside_period" and period["clause_id"] == "C-01"


def test_unknown_incident_type():
    result = synthetic("CLM-SYN-001")
    result.claim.incident.type = "vandalism"
    cov = check(build(result), "coverage")
    assert cov["status"] == "unknown" and cov["clause_id"] is None



@pytest.mark.parametrize("incident_type", ["theft", "glass"])
def test_a_coverage_line_without_a_clause_is_unknown(incident_type):
    """The policy lists theft and glass, but the contract has only a collision clause. BM25 still returned
    C-01 (through words like "covered") and the claim was paid under it; found by a jury-style audit."""
    result = synthetic("CLM-SYN-001")
    result.claim.incident.type = incident_type
    cov = check(build(result), "coverage")
    assert cov["status"] == "unknown" and cov["clause_id"] is None
    assert "no contract clause grants it" in cov["reason"]


@pytest.mark.parametrize("incident_type", ["theft", "glass"])
def test_a_claim_without_a_contract_clause_goes_to_a_person(incident_type):
    from vericlaim import orchestrator

    result = synthetic("CLM-SYN-001")
    result.claim.incident.type = incident_type
    d = orchestrator.run(result).decision
    assert (d.coverage_decision, d.route, d.rule) == ("undetermined", "human_review", 0)
    assert "C-01" not in d.citations and d.eligible_amount_eur is None


def test_missing_policy_gives_unknown_coverage_without_crashing():
    result = synthetic("CLM-SYN-001")
    result.claim.policy = None
    store = build(result)
    assert check(store, "coverage")["status"] == "unknown"
    assert check(store, "period")["status"] == "unknown"


def test_unreadable_contract_is_an_observable_error(tmp_path):
    store = build(synthetic("CLM-SYN-001"), contract_path=tmp_path / "missing.md")
    assert [e.state for e in store.error_states] == [ErrorState.EXTRACTION_FAILED]
    assert not store.has("ev-contract-coverage-check")


def test_contract_without_clause_sections_is_an_observable_error(tmp_path):
    bad = tmp_path / "contract.md"
    bad.write_text("# A contract\n\nJust prose, no clause headings.\n", encoding="utf-8")
    store = build(synthetic("CLM-SYN-001"), contract_path=bad)
    assert store.error_states[-1].stage == "contract_rag"


def test_parse_contract_ignores_text_after_another_heading():
    clauses = parse_contract("## Clause C-01 - A\n\nBody A.\n\n# Annex\n\nNot part of C-01.\n")
    assert clauses == [Clause("C-01", "A", "Body A.")]


def test_rag_reads_only_the_store(tmp_path):
    """The claim argument is unused: the stage works with the raw attachments gone."""
    result = synthetic("CLM-SYN-004")
    store = result.new_store()
    form_agent.run(result.claim, store)
    policy_agent.run(result.claim, store)
    contract_rag.run(None, store)
    assert check(store, "coverage")["status"] == "excluded"


# --- dev set: coverage and period follow the case templates ---------------------------


def _dev_cases():
    meta = {m["claim_id"]: m["template"] for m in json.loads(
        (ROOT / "eval/dev/cases-meta.json").read_text(encoding="utf-8"))}
    return [(r, meta[r.claim_id]) for r in load_claims(ROOT / "eval/dev")]


@pytest.mark.parametrize("result, template", _dev_cases(), ids=lambda x: getattr(x, "claim_id", x))
def test_dev_set_coverage_and_period(result, template):
    store = build(result)
    cov, period = check(store, "coverage")["status"], check(store, "period")["status"]
    if template == "unknown_policy":
        assert cov == "unknown"
    elif template.startswith("excluded"):
        assert cov == "excluded"
    else:
        assert cov == "in_scope"
    if template.startswith("outside"):
        assert period == "outside_period"
    elif template != "unknown_policy" and not template.startswith("excluded"):
        assert period == "in_period"


def test_unreadable_contract_error_has_no_absolute_path(tmp_path):
    import re

    from vericlaim.agents import contract_rag as rag
    from vericlaim.schemas import EvidenceStore

    store = EvidenceStore(claim_id="CLM-X")
    missing = (Path(__file__).resolve().parents[1] / "data/synthetic-dataset/contracts/missing.md")
    rag.run(None, store, contract_path=missing)
    err = store.error_states[-1]
    assert err.source_ref == "data/synthetic-dataset/contracts/missing.md"
    assert not re.search(r"[A-Za-z]:[\\/]|\\", err.message + err.source_ref)
