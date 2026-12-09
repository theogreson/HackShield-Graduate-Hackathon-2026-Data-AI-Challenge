from pathlib import Path

import pytest

from vericlaim.agents import policy_agent
from vericlaim.ingest import load_claim, load_claims
from vericlaim.schemas import SourceType

ROOT = Path(__file__).resolve().parents[1]


def run(result):
    store = result.new_store()
    policy_agent.run(result.claim, store)
    return store


def synthetic(claim_id):
    return next(r for r in load_claims(ROOT / "data/synthetic-dataset") if r.claim.claim_id == claim_id)


def test_synthetic_policy_evidence():
    store = run(synthetic("CLM-SYN-003"))
    assert all(e.source_type is SourceType.CONTRACT for e in store.evidences)
    assert store.get("ev-policy-coverage").attributes["coverage"] == ["collision_damage"]
    assert store.get("ev-policy-period").attributes == {
        "policy_id": "POL-SYN-AUTO-003", "effective_from": "2026-06-01", "effective_to": "2026-12-31"}
    assert store.get("ev-policy-deductible").attributes["deductible_eur"] == 750
    assert store.get("ev-policy-coverage").source_ref == "policies.json#POL-SYN-AUTO-003/coverage"


def test_liability_only_policy():
    store = run(synthetic("CLM-SYN-004"))
    assert store.get("ev-policy-coverage").attributes["coverage"] == ["third_party_liability"]
    assert store.get("ev-policy-deductible").attributes["deductible_eur"] == 0


def test_sample_embedded_policy_french_label_and_no_period():
    store = run(load_claim(ROOT / "data/sample-claim"))
    cov = store.get("ev-policy-coverage").attributes
    assert cov["coverage"] == ["collision_damage"] and cov["coverage_raw"] == ["dommages collision"]
    assert not store.has("ev-policy-period")  # the sample policy has no dates
    assert store.get("ev-policy-deductible").attributes["deductible_eur"] == 300


def test_unknown_policy_gives_no_evidence():
    result = synthetic("CLM-SYN-001")
    result.claim.policy = None
    assert run(result).evidences == []


@pytest.mark.parametrize("label, canon", [
    ("Dommages collision", "collision_damage"), ("Bris de glace", "glass"), ("Vol", "theft"),
    ("Responsabilité civile", "third_party_liability"), ("roadside assistance", "roadside_assistance")])
def test_canonical_coverage(label, canon):
    assert policy_agent.canonical_coverage(label) == canon
