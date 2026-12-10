from pathlib import Path

from vericlaim.agents import form_agent
from vericlaim.ingest import load_claim, load_claims, parse_claim

ROOT = Path(__file__).resolve().parents[1]


def run(result):
    store = result.new_store()
    form_agent.run(result.claim, store)
    return store


def synthetic():
    return {r.claim.claim_id: r for r in load_claims(ROOT / "data/synthetic-dataset")}


def test_synthetic_form_evidence():
    store = run(synthetic()["CLM-SYN-003"])
    assert store.get("ev-form-incident-date").attributes == {"incident_date": "2026-11-25"}
    assert store.get("ev-form-incident-type").attributes == {"incident_type": "collision", "inferred": False}
    assert store.get("ev-form-declared-amount").attributes == {"amount_eur": 9800}
    damage = store.get("ev-form-declared-damage").attributes
    assert damage["severity"] == "major" and damage["hedged"] and damage["hedge_words"] == ["alleged"]
    assert store.get("ev-form-incident-date").source_ref.endswith("claims.json#/2#/incident/date")


def test_sample_form_infers_type_and_zone():
    store = run(load_claim(ROOT / "data/sample-claim"))
    t = store.get("ev-form-incident-type")
    assert t.attributes == {"incident_type": "collision", "inferred": True} and t.confidence < 1
    assert store.get("ev-form-declared-damage").attributes["zones"] == ["left_side"]
    assert store.get("ev-form-declared-amount").source_ref.endswith("#/incident/estimated_amount_eur")
    assert store.has("ev-form-declared-at")


def test_mechanical_failure_and_no_zone():
    store = run(synthetic()["CLM-SYN-004"])
    assert store.get("ev-form-incident-type").attributes["incident_type"] == "mechanical_failure"
    damage = store.get("ev-form-declared-damage").attributes
    assert damage["zones"] == [] and damage["severity"] is None and not damage["hedged"]


def test_missing_fields_are_skipped_not_reported_twice(tmp_path):
    result = parse_claim({"claim_id": "CLM-X", "policy_id": "P", "incident": {}}, tmp_path, "x.json", {})
    store = run(result)
    assert store.evidences == []
    assert len(store.error_states) == len(result.errors)  # only ingest's errors


def test_keyword_helpers():
    assert form_agent.infer_type("Vol du vehicule sur un parking") == "theft"
    assert form_agent.infer_type("Fissure du pare-brise") == "glass"
    assert form_agent.infer_type("Nothing specific") is None
    assert form_agent.infer_type("Véhicule volé la nuit") == "theft"
    assert form_agent.declared_severity("Rayure légère") == "minor"
    assert form_agent.declared_severity("Light scratch on the rear bumper") == "minor"
    assert form_agent.declared_severity("Impact on the hood") is None


def _damage(tmp_path, description):
    result = parse_claim({"claim_id": "CLM-X", "policy_id": "P",
                          "incident": {"date": "2026-11-17", "type": "collision", "description": description}},
                         tmp_path, "x.json", {})
    return run(result).get("ev-form-declared-damage")


def test_a_description_with_no_vehicle_is_flagged(tmp_path):
    damage = _damage(tmp_path, "Kitchen fire in my apartment destroyed the oven and the walls.")
    assert damage.attributes["other_line_words"] == ["apartment", "kitchen"]
    assert damage.attributes["vehicle_words"] == []
    assert "mentions ['apartment', 'kitchen'] and no vehicle" in damage.claim


def test_a_car_claim_that_names_a_house_is_not_flagged(tmp_path):
    damage = _damage(tmp_path, "Reversed into my neighbour's house wall while parking.")
    assert damage.attributes["other_line_words"] == ["house"] and damage.attributes["vehicle_words"]
    assert "no vehicle" not in damage.claim


def test_ordinary_car_descriptions_record_no_domain_words(tmp_path):
    for text in ("Hail dented the roof.", "Rayure sur la portiere avant gauche.", "Impact on the hood"):
        assert "other_line_words" not in _damage(tmp_path, text).attributes, text
