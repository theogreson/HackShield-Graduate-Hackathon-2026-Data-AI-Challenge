"""The organizers' sample EvidenceStore must load into our models unchanged."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.test_contract_schema import validate
from vericlaim.schemas import ConsistencyStatus, EvidenceStore, FraudRisk, SourceType
from vericlaim.zones import normalize_zone

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads((ROOT / "data/sample-claim/expected-evidence-store.json").read_text(encoding="utf-8"))


def test_sample_store_validates():
    store = EvidenceStore.model_validate(SAMPLE)
    assert store.claim_id == "CLM-DEMO-001"
    assert len(store.evidences) == 6
    assert store.is_complete()
    assert store.consistency.status is ConsistencyStatus.CONSISTENT
    assert store.fraud.risk is FraudRisk.UNKNOWN  # not in the starter file: safe default
    assert [e.evidence_id for e in store.by_source(SourceType.CONTRACT)] == ["ev-policy-collision-coverage"]


def test_sample_store_round_trips_through_contract():
    store = EvidenceStore.model_validate(SAMPLE)
    validate(SAMPLE)
    validate(store.to_contract_dict())


def test_sample_image_zones_normalize():
    store = EvidenceStore.model_validate(SAMPLE)
    zones = {e.evidence_id: normalize_zone(e.attributes["zone"]) for e in store.by_source(SourceType.IMAGE)}
    assert zones == {
        "ev-image-left-side-damage": "front_left_door",
        "ev-image-front-bumper-clear": "front_bumper",
        "ev-image-rear-view-clear": "rear",
    }


@pytest.mark.parametrize("bad_id", ["image-left", "ev-Image-Left", "ev_image_left", "ev-image left"])
def test_sample_store_with_bad_id_rejected(bad_id):
    doc = copy.deepcopy(SAMPLE)
    doc["evidences"][2]["evidence_id"] = bad_id
    with pytest.raises(ValidationError):
        EvidenceStore.model_validate(doc)
